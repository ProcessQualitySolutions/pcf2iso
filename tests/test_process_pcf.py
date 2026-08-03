"""The one-command pipeline: offer options -> split -> render -> export."""

import csv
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


def test_connected_file_without_keys_renders_immediately(
        tmp_path, example_path, capsys):
    # No grouping key and one connected group: every option is the same
    # drawing set, so there is nothing to ask -- render, don't menu.
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path)
    out = _run(capsys, target, "--json")
    assert out["status"] == "ok"
    assert out["scheme"] == {"type": "none", "decided_by": "trivial"}
    assert out["files"][0]["action"] == "rendered"
    assert (root / "drawings" / f"{target.stem}.pdf").is_file()
    assert (root / "drawings" / f"{target.stem}_welds.csv").is_file()
    assert (root / "drawings" / f"{target.stem}_cuts.csv").is_file()
    # a trivial decision is not persisted as job policy
    assert load_config(root).split_mode is None


def test_first_run_offers_four_options_with_stats(
        tmp_path, example_path, capsys):
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json")
    assert out["status"] == "needs_decision"
    by_id = {o["id"]: o for o in out["options"]}
    assert set(by_id) == {"none", "key", "distance", "hybrid"}
    assert [by_id[k]["option"] for k in ("none", "key", "distance", "hybrid")] \
        == [1, 2, 3, 4]
    # 10 components split into two spools of 5
    assert by_id["none"]["drawings"] == 1
    assert by_id["none"]["avg_components"] == 10
    assert by_id["key"]["key"] == "SPOOL-IDENTIFIER"
    assert by_id["key"]["drawings"] == 2
    assert by_id["key"]["avg_components"] == 5
    assert by_id["hybrid"]["spool_key"] == "SPOOL-IDENTIFIER"
    assert by_id["hybrid"]["field_welds"] >= 1
    assert out["recommendation"]["id"] in by_id
    assert out["target_components_per_drawing"] == [10, 20]
    # a menu run writes nothing and persists nothing
    assert not list((root / "working").glob("*.pcf"))
    assert not list((root / "drawings").glob("*.pdf"))
    assert load_config(root).split_mode is None


def test_apply_key_splits_renders_exports_and_persists(
        tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json", "--split", "key",
               "--key", "SPOOL-IDENTIFIER", "--apply")
    assert out["status"] == "ok"
    report = out["files"][0]
    assert report["action"] == "split_and_rendered"
    assert [s["value"] for s in report["sheets"]] == ["SP-1", "SP-2"]
    for entry in report["sheets"]:
        sheet = root / "working" / entry["sheet"]
        assert sheet.is_file()
        stem = sheet.stem
        for suffix in (".pdf", "_welds.csv", "_bom.csv", "_cuts.csv"):
            assert (root / "drawings" / (stem + suffix)).is_file()
    # the chosen option became the job policy
    config = load_config(root)
    assert config.split_mode == "key"
    assert config.split_key == "SPOOL-IDENTIFIER"


def test_auto_split_applies_the_recommendation(
        tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    config = load_config(root)
    config.auto_split = True
    from pcf import save_config
    save_config(root, config)
    out = _run(capsys, target, "--json")
    assert out["status"] == "ok"
    # 10 components averages inside the 10-20 target -> "none" wins
    assert out["scheme"]["type"] == "none"
    assert out["scheme"]["decided_by"] == "auto"
    assert out["files"][0]["action"] == "rendered"
    assert load_config(root).split_mode == "none"


def test_disagreeing_keys_appear_as_alternates(tmp_path, example_path, capsys):
    # SPOOL-IDENTIFIER halves vs AREA thirds: both fully coherent but
    # different granularity -- the menu shows the best with alternates.
    root = init_project(tmp_path / "job")
    doc = load(example_path)
    comps = doc.real_components()
    half, third = len(comps) // 2, len(comps) // 3
    for n, comp in enumerate(comps):
        comp.set("SPOOL-IDENTIFIER", "SP-1" if n < half else "SP-2")
        comp.set("AREA", f"A-{min(n // third, 2)}")
    target = root / "source" / example_path.name
    save(doc, target)
    out = _run(capsys, target, "--json")
    assert out["status"] == "needs_decision"
    key_opt = next(o for o in out["options"] if o["id"] == "key")
    offered = {key_opt["key"]} | {a["key"] for a in key_opt["alternates"]}
    assert {"SPOOL-IDENTIFIER", "AREA"} <= offered
    assert not list((root / "working").glob("*.pcf"))
    assert not list((root / "drawings").glob("*.pdf"))


def test_explicit_distance_skips_the_menu(tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json", "--distance", "1000", "--apply")
    assert out["scheme"]["type"] == "distance"
    assert out["scheme"]["decided_by"] == "cli"
    assert out["files"][0]["action"] == "rendered"  # one connected group
    config = load_config(root)
    assert config.split_mode == "distance"
    assert config.split_distance == 1000


def test_hybrid_declares_field_welds_between_spools(
        tmp_path, example_path, capsys):
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json", "--split", "hybrid", "--apply")
    assert out["status"] == "ok"
    assert out["scheme"]["type"] == "hybrid"
    assert out["scheme"]["key"] == "SPOOL-IDENTIFIER"
    # fully connected model: one drawing, spools annotated on it
    assert out["files"][0]["action"] == "rendered"
    with open(root / "drawings" / f"{target.stem}_welds.csv",
              newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert all("spool" in row and "notes" in row for row in rows)
    boundary = [r for r in rows if r["notes"] == "Field Weld"]
    assert boundary, "expected at least one declared field weld"
    for row in boundary:
        assert row["spool"] == "SP-1 / SP-2"
        assert row["label"] in ("FW", "FFW")
    interior = [r for r in rows if r["notes"] == ""]
    assert all(r["spool"] in ("SP-1", "SP-2") for r in interior)
    config = load_config(root)
    assert config.split_mode == "hybrid"
    assert config.spool_key == "SPOOL-IDENTIFIER"

    # persisted policy makes the next session a single invocation
    out = _run(capsys, target, "--json")
    assert out["status"] == "ok"
    assert out["scheme"]["decided_by"] == "project"


def test_express_skips_the_analysis_and_implies_apply(
        tmp_path, example_path, capsys):
    # The user said "skip the stats, split by spool": one invocation, no
    # menu, no --apply, and the record says the choice was theirs.
    pytest.importorskip("fpdf")
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json", "--express",
               "--split", "key", "--key", "SPOOL-IDENTIFIER")
    assert out["status"] == "ok"
    assert out["scheme"]["decided_by"] == "express"
    report = out["files"][0]
    assert report["action"] == "split_and_rendered"
    assert [s["value"] for s in report["sheets"]] == ["SP-1", "SP-2"]
    for entry in report["sheets"]:
        assert (root / "working" / entry["sheet"]).is_file()
        stem = Path(entry["sheet"]).stem
        assert (root / "drawings" / (stem + ".pdf")).is_file()
    config = load_config(root)
    assert config.split_mode == "key"
    assert config.split_key == "SPOOL-IDENTIFIER"
    assert "express" in (root / "wiki.md").read_text(encoding="utf-8")


def test_express_without_a_named_split_is_refused(tmp_path, example_path):
    # Nothing to be express about: falling through to project.json or the
    # recommendation would be the guess the flag disclaims.
    import process_pcf

    _root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    with pytest.raises(SystemExit) as excinfo:
        process_pcf.main([str(target), "--express", "--json"])
    assert "--express needs the split named" in str(excinfo.value)


def test_menu_tells_the_agent_the_analysis_is_skippable(
        tmp_path, example_path, capsys):
    _root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    out = _run(capsys, target, "--json")
    assert out["status"] == "needs_decision"
    assert "express" in out["express_hint"]


def test_legacy_split_key_config_still_means_key_mode(
        tmp_path, example_path, capsys):
    root, target = _make_project(tmp_path, example_path, stamp_spools=True)
    config = load_config(root)
    config.split_key = "SPOOL-IDENTIFIER"  # pre-split_mode project.json
    from pcf import save_config
    save_config(root, config)
    out = _run(capsys, target, "--json")
    assert out["status"] == "needs_confirmation"
    assert out["scheme"]["type"] == "key"
    assert out["scheme"]["decided_by"] == "project"
    assert [s["value"] for s in out["files"][0]["sheets"]] == ["SP-1", "SP-2"]
