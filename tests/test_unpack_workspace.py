"""unpack_workspace.py: restore a transport zip into the workspace tree."""

import json
import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))


def _make_zip(path, files, wrap=""):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(wrap + name, data)
    return path


WORKSPACE_FILES = {
    "project.json": "{}",
    "wiki.md": "# Project log\n",
    "source/line.pcf": "ISOMETRIC\n",
    "drawings/line.pdf": "%PDF-fake",
    "drawings/line_welds.csv": "weld_number\n1\n",
}


def _run(capsys, *argv):
    import unpack_workspace

    assert unpack_workspace.main([str(a) for a in argv]) == 0
    return json.loads(capsys.readouterr().out)


def test_unpacks_tree_next_to_zip(tmp_path, capsys):
    zip_path = _make_zip(tmp_path / "outputs.zip", WORKSPACE_FILES)
    (report,) = _run(capsys, zip_path, "--json")
    dest = tmp_path / "pcf2isometric"
    assert Path(report["dest"]) == dest
    assert report["written"] == len(WORKSPACE_FILES)
    for name in WORKSPACE_FILES:
        assert (dest / name).is_file()
    assert zip_path.is_file()  # kept unless --delete-zip


def test_strips_single_wrapping_folder_and_deletes_zip(tmp_path, capsys):
    zip_path = _make_zip(tmp_path / "outputs.zip", WORKSPACE_FILES,
                         wrap="pcf2isometric_job/")
    (report,) = _run(capsys, zip_path, "--json", "--delete-zip")
    dest = tmp_path / "pcf2isometric"
    assert (dest / "source" / "line.pcf").is_file()
    assert report["zip_deleted"] is True
    assert not zip_path.exists()


def test_merges_into_existing_workspace_root(tmp_path, capsys):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    zip_path = _make_zip(tmp_path / "outputs.zip", WORKSPACE_FILES)
    (report,) = _run(capsys, zip_path, "--json")
    assert Path(report["dest"]) == tmp_path
    assert (tmp_path / "drawings" / "line.pdf").is_file()
    # the merge is logged to the workspace wiki
    assert "unpacked transport zip" in (
        (tmp_path / "wiki.md").read_text(encoding="utf-8"))


def test_identical_skipped_and_changed_archived(tmp_path, capsys):
    # no project.json in this zip: no wiki logging, so counts stay pure
    files = {k: v for k, v in WORKSPACE_FILES.items()
             if k not in ("project.json", "wiki.md")}
    zip_path = _make_zip(tmp_path / "outputs.zip", files)
    dest = tmp_path / "pcf2isometric"
    _run(capsys, zip_path, "--json")

    # second unpack of the same zip: everything identical, nothing rewritten
    (report,) = _run(capsys, zip_path, "--json")
    assert report["written"] == 0
    assert report["identical_skipped"] == len(files)
    assert report["archived"] == 0

    # a locally changed file is archived, never overwritten in place
    changed = dest / "drawings" / "line_welds.csv"
    changed.write_text("weld_number\n1\n2\n", encoding="utf-8")
    (report,) = _run(capsys, zip_path, "--json")
    assert report["archived"] == 1
    assert changed.read_text(encoding="utf-8") == "weld_number\n1\n"
    archived = list((dest / "drawings" / "archive").iterdir())
    assert len(archived) == 1


def test_refuses_non_workspace_zip(tmp_path, capsys):
    zip_path = _make_zip(tmp_path / "random.zip", {"readme.txt": "hi"})
    import unpack_workspace

    with pytest.raises(SystemExit, match="workspace zip"):
        unpack_workspace.main([str(zip_path)])


def test_refuses_zip_slip_paths(tmp_path):
    zip_path = _make_zip(tmp_path / "evil.zip",
                         {"project.json": "{}", "../escape.txt": "no"})
    import unpack_workspace

    with pytest.raises(SystemExit, match="unsafe path"):
        unpack_workspace.main([str(zip_path)])
