"""split_stats.py: read-only four-option statistics, per file + aggregate."""

import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from pcf import init_project, load, load_config, save  # noqa: E402


def _stamp_spools(example_path, target, values=("SP-1", "SP-2")):
    doc = load(example_path)
    comps = doc.real_components()
    half = len(comps) // 2
    for n, comp in enumerate(comps):
        comp.set("SPOOL-IDENTIFIER", values[0] if n < half else values[1])
    save(doc, target)


def _run(capsys, *argv):
    import split_stats

    assert split_stats.main([str(a) for a in argv]) == 0
    return json.loads(capsys.readouterr().out)


def test_single_file_stats_and_read_only(tmp_path, example_path, capsys):
    root = init_project(tmp_path / "job")
    target = root / "source" / example_path.name
    _stamp_spools(example_path, target)
    before = (root / "project.json").read_text(encoding="utf-8")

    out = _run(capsys, target, "--json")
    assert out["target_components_per_drawing"] == [10, 20]
    entry = out["files"][0]
    by_id = {o["id"]: o for o in entry["options"]}
    assert set(by_id) == {"none", "key", "distance", "hybrid"}
    assert by_id["key"]["key"] == "SPOOL-IDENTIFIER"
    assert by_id["key"]["drawings"] == 2
    assert by_id["hybrid"]["field_welds"] >= 1
    assert entry["recommendation"]["id"] in by_id
    # single file: the aggregate is the file's own numbers
    assert out["aggregate"]["options"] == entry["options"]
    assert out["aggregate"]["components"] == entry["components"]

    # read-only: nothing written, nothing rendered, nothing persisted
    assert not list((root / "working").glob("*.pcf"))
    assert not list((root / "drawings").iterdir())
    assert (root / "project.json").read_text(encoding="utf-8") == before
    assert load_config(root).split_mode is None


def test_collection_aggregates_and_reports_per_file(
        tmp_path, example_path, capsys):
    root = init_project(tmp_path / "job")
    a = root / "source" / "line_a.pcf"
    b = root / "source" / "line_b.pcf"
    _stamp_spools(example_path, a, ("A-1", "A-2"))
    _stamp_spools(example_path, b, ("B-1", "B-2"))

    out = _run(capsys, root / "source", "--json")
    assert len(out["files"]) == 2
    agg = {o["id"]: o for o in out["aggregate"]["options"]}
    # two 10-component files: none = 2 drawings, key = 4 spool sheets
    assert out["aggregate"]["components"] == 20
    assert agg["none"]["drawings"] == 2
    assert agg["key"]["drawings"] == 4
    per = {o["id"]: o for o in out["files"][0]["options"]}
    assert per["none"]["drawings"] == 1
    assert per["key"]["drawings"] == 2


def test_target_override_changes_recommendation(
        tmp_path, example_path, capsys):
    root = init_project(tmp_path / "job")
    target = root / "source" / example_path.name
    _stamp_spools(example_path, target)
    # 10-comp file, spools of 5: a 4-6 target makes the key split the winner
    out = _run(capsys, target, "--json", "--target", "4-6")
    assert out["files"][0]["recommendation"]["id"] == "key"


def test_plain_file_without_keys_is_trivial(tmp_path, example_path, capsys):
    root = init_project(tmp_path / "job")
    target = root / "source" / example_path.name
    shutil.copy(example_path, target)
    out = _run(capsys, target, "--json")
    assert out["aggregate"]["trivial"] is True
    assert {o["id"] for o in out["aggregate"]["options"]} == {"none", "distance"}
