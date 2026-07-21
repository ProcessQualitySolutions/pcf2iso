"""The one-command pipeline: decide -> split -> render -> export in one run."""

import json
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from pcf import init_project, load, load_config, save  # noqa: E402


def _make_project(tmp_path, example_path, stamp_spools=False):
    root = init_project(tmp_path / "job")
    target = root / "source" / example_path.name
    if stamp_spools:
        doc = load(example_path)
        comps = doc.real_components()
        half = len(comps) // 2
        for n, comp in enumerate(comps):
            comp.set("SPOOL-IDENTIFIER", "SP-1" if n < half else "SP-2")
        save(doc, target)
    else:
        shutil.copy(example_path, target)
    return root, target


def _run(capsys, *argv):
    import process_pcf

    assert process_pcf.main([str(a) for a in argv]) == 0
    return json.loads(capsys.readouterr().out)


def test_connected_file_renders_immediately(tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path)
    out = _run(capsys, target, "--json")
    assert out["status"] == "ok"
    assert out["scheme"]["type"] == "distance"
    assert out["files"][0]["action"] == "rendered"
    assert (root / "drawings" / f"{target.stem}.pdf").is_file()
    assert (root / "drawings" / f"{target.stem}_welds.csv").is_file()
    assert (root / "drawings" / f"{target.stem}_cuts.csv").is_file()


def test_survey_decides_key_and_asks_before_splitting(
        tmp_path, example_path, capsys):
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json")
    assert out["status"] == "needs_confirmation"
    assert out["scheme"] == {"type": "key", "key": "SPOOL-IDENTIFIER",
                             "decided_by": "survey"}
    report = out["files"][0]
    assert report["action"] == "awaiting_confirmation"
    assert [s["value"] for s in report["sheets"]] == ["SP-1", "SP-2"]
    # a dry run writes nothing and persists nothing
    assert not list((root / "working").glob("*.pcf"))
    assert load_config(root).split_key is None


def test_apply_splits_renders_exports_and_persists(
        tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json", "--apply")
    assert out["status"] == "ok"
    report = out["files"][0]
    assert report["action"] == "split_and_rendered"
    for entry in report["sheets"]:
        sheet = root / "working" / entry["sheet"]
        assert sheet.is_file()
        stem = sheet.stem
        for suffix in (".pdf", "_welds.csv", "_bom.csv", "_cuts.csv"):
            name = stem + suffix if suffix.startswith("_") else stem + suffix
            assert (root / "drawings" / name).is_file()
    # the survey-decided key became the job scheme
    assert load_config(root).split_key == "SPOOL-IDENTIFIER"


def test_auto_split_pulls_the_trigger_without_apply(
        tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    config = load_config(root)
    config.auto_split = True
    from pcf import save_config
    save_config(root, config)
    out = _run(capsys, target, "--json")
    assert out["status"] == "ok"
    assert out["files"][0]["action"] == "split_and_rendered"


def test_disagreeing_plausible_keys_ask_the_user(
        tmp_path, example_path, capsys):
    # SPOOL-IDENTIFIER halves vs AREA thirds: both fully coherent but
    # different granularity -- the user must pick, nothing is written.
    root = init_project(tmp_path / "job")
    doc = load(example_path)
    comps = doc.real_components()
    half, third = len(comps) // 2, len(comps) // 3
    for n, comp in enumerate(comps):
        comp.set("SPOOL-IDENTIFIER", "SP-1" if n < half else "SP-2")
        comp.set("AREA", f"A-{min(n // third, 2)}")
    target = root / "source" / example_path.name
    save(doc, target)
    out = _run(capsys, target, "--json", "--apply")
    assert out["status"] == "needs_decision"
    keys = {c["key"] for c in out["candidates"]}
    assert {"SPOOL-IDENTIFIER", "AREA"} <= keys
    assert not list((root / "working").glob("*.pcf"))
    assert not list((root / "drawings").glob("*.pdf"))


def test_explicit_distance_overrides_survey(tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json", "--distance", "1000")
    assert out["scheme"]["decided_by"] == "cli"
    assert out["files"][0]["action"] == "rendered"  # one connected group
