"""Zips are transport, never a deliverable -- the mechanical checks.

Two layers are covered here:
  * the library/script guard, which DETECTS an archive that already exists
    in a workspace or CAD folder (find_stray_archives + every entry point
    that reports it), and
  * hooks/no_zip_guard.py, which PREVENTS one by refusing the shell
    command that would create it.
"""

import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "hooks"))

from pcf import (  # noqa: E402
    find_stray_archives,
    init_project,
    is_archive,
    load_config,
    save_config,
)


def _workspace(tmp_path, example_path, name="job"):
    root = init_project(tmp_path / name)
    shutil.copy(example_path, root / "source" / example_path.name)
    return root


def _zip_at(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("project.json", "{}")
    return path


# --------------------------------------------------------------- detection


@pytest.mark.parametrize("name,expected", [
    ("outputs.zip", True),
    ("job.7z", True),
    ("workspace.tar.gz", True),
    ("workspace.TGZ", True),
    ("spool.pcf", False),
    ("drawing.pdf", False),
    ("welds.csv", False),
    # a name that merely contains "zip" is not an archive
    ("zipmap_notes.md", False),
])
def test_is_archive(name, expected):
    assert is_archive(name) is expected


def test_finds_archives_anywhere_in_the_tree(tmp_path, example_path):
    root = _workspace(tmp_path, example_path)
    _zip_at(root / "outputs.zip")
    _zip_at(root / "drawings" / "sheets.zip")
    found = find_stray_archives(root)
    assert sorted(p.name for p in found) == ["outputs.zip", "sheets.zip"]


def test_finds_archives_in_the_cad_folder_too(tmp_path, example_path):
    root = _workspace(tmp_path, example_path)
    cad = tmp_path / "Plant3D"
    _zip_at(cad / "Isometrics" / "delivered.zip")
    assert find_stray_archives(root) == []
    assert [p.name for p in find_stray_archives(root, cad)] == ["delivered.zip"]


def test_clean_workspace_finds_nothing(tmp_path, example_path):
    assert find_stray_archives(_workspace(tmp_path, example_path)) == []


def test_no_double_reporting_when_the_workspace_is_inside_the_cad_folder(
        tmp_path, example_path):
    # init_project.py's default placement: <cad>/pcf2isometric/
    cad = tmp_path / "Plant3D"
    cad.mkdir()
    root = init_project(cad / "pcf2isometric")
    _zip_at(root / "outputs.zip")
    assert len(find_stray_archives(root, cad)) == 1


# ------------------------------------------------------------- entry points


def test_check_source_reports_a_stray_zip_as_a_problem(
        tmp_path, example_path, capsys):
    import check_source

    cad = tmp_path / "Plant3D"
    cad.mkdir()
    shutil.copy(example_path, cad / example_path.name)
    root = _workspace(tmp_path, example_path)
    config = load_config(root)
    config.src_dir = str(cad)
    save_config(root, config)
    _zip_at(cad / "handed_over.zip")

    assert check_source.main(["--project", str(root), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [Path(p).name for p in report["stray_archives"]] == ["handed_over.zip"]
    assert any("never a deliverable" in p for p in report["problems"])
    assert report["in_sync"] is False
    assert report["deliverable"] == str(root)


def test_validate_pcf_fails_on_a_stray_zip(tmp_path, example_path, capsys):
    import validate_pcf

    root = _workspace(tmp_path, example_path)
    source = root / "source"
    assert validate_pcf.main([str(source)]) == 0

    _zip_at(root / "outputs.zip")
    assert validate_pcf.main([str(source)]) == 1
    assert "never a deliverable" in capsys.readouterr().out

    # the PCF-only lint still passes: the defect is the delivery, not the pipe
    assert validate_pcf.main([str(source), "--no-workspace-check"]) == 0


def test_validate_pcf_checks_each_workspace_once(tmp_path, example_path, capsys):
    import validate_pcf

    root = _workspace(tmp_path, example_path)
    shutil.copy(example_path,
                root / "source" / f"second_{example_path.name}")
    _zip_at(root / "outputs.zip")

    validate_pcf.main([str(root / "source"), "--json"])
    issues = json.loads(capsys.readouterr().out)
    strays = [i for i in issues if "never a deliverable" in i["message"]]
    assert len(strays) == 1


def test_process_pcf_names_the_deliverable_and_flags_archives(
        tmp_path, example_path, capsys):
    import process_pcf

    root = _workspace(tmp_path, example_path)
    _zip_at(root / "outputs.zip")
    assert process_pcf.main([str(root / "source"), "--json", "--split",
                             "none", "--apply"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["deliverable"] == str(root)
    assert "never zip it" in report["deliverable_form"]
    assert [Path(p).name for p in report["stray_archives"]] == ["outputs.zip"]


def test_process_pcf_text_output_prints_the_banner(
        tmp_path, example_path, capsys):
    import process_pcf

    root = _workspace(tmp_path, example_path)
    _zip_at(root / "outputs.zip")
    assert process_pcf.main([str(root / "source"), "--split", "none",
                             "--apply"]) == 0
    out = capsys.readouterr().out
    assert "ARCHIVE FOUND" in out
    assert "unpack_workspace.py" in out
    assert f"deliverable: {root}" in out


def test_render_iso_names_the_deliverable(tmp_path, example_path, capsys):
    import render_iso

    root = _workspace(tmp_path, example_path)
    assert render_iso.main([str(root / "source" / example_path.name)]) == 0
    out = capsys.readouterr().out
    assert f"deliverable: {root}" in out
    assert "do not zip it" in out


def test_init_project_states_the_deliverable(tmp_path, capsys):
    import init_project as init_script

    assert init_script.main([str(tmp_path / "job")]) == 0
    assert "do not zip it" in capsys.readouterr().out


# ------------------------------------------------------------------- hook


def _decide(command, cwd=None):
    import no_zip_guard

    return no_zip_guard.decide(command, str(cwd) if cwd else None)


@pytest.fixture
def hook_workspace(tmp_path, example_path):
    return _workspace(tmp_path, example_path, name="hookjob")


@pytest.mark.parametrize("command", [
    'Compress-Archive -Path {ws} -DestinationPath C:/tmp/job.zip',
    'zip -r job.zip {ws}',
    'cd /tmp && zip -r job.zip {ws}',
    '7z a job.7z {ws}',
    'tar -czf job.tar.gz {ws}',
    'python -c "import shutil; shutil.make_archive(\'job\', \'zip\', r\'{ws}\')"',
    'python -c "import zipfile; zipfile.ZipFile(\'{ws}/o.zip\', \'w\')"',
])
def test_hook_denies_archiving_a_workspace(command, hook_workspace):
    reason = _decide(command.format(ws=hook_workspace))
    assert reason is not None
    assert "never a deliverable" in reason


def test_hook_denies_when_only_the_cwd_is_the_workspace(hook_workspace):
    assert _decide("zip -r ../out.zip .", cwd=hook_workspace) is not None
    assert _decide("zip -r ../out.zip .",
                   cwd=hook_workspace / "drawings") is not None


def test_hook_denies_a_command_naming_a_pcf_file(tmp_path):
    assert _decide("zip -r spools.zip line_101.pcf") is not None


@pytest.mark.parametrize("command", [
    "python scripts/unpack_workspace.py job.zip --delete-zip",
    "Expand-Archive -Path job.zip -DestinationPath {ws}",
    "unzip job.zip -d {ws}",
    "tar -xzf job.tar.gz -C {ws}",
    "rm {ws}/outputs.zip",                    # deleting a stray is the fix
    "Remove-Item {ws}/outputs.zip",
    "ls {ws}/drawings",
    "python scripts/render_iso.py {ws}/working/a.pcf",
])
def test_hook_allows_the_fix_and_ordinary_work(command, hook_workspace):
    assert _decide(command.format(ws=hook_workspace)) is None


def test_hook_ignores_unrelated_archiving(tmp_path):
    assert _decide("zip -r photos.zip ~/Pictures", cwd=tmp_path) is None
    assert _decide("tar -czf logs.tar.gz /var/log", cwd=tmp_path) is None


def test_hook_exempts_the_skills_own_build(tmp_path):
    assert _decide("python package.py", cwd=REPO_ROOT) is None
    assert _decide("python package.py -o pcf2isometric.skill",
                   cwd=REPO_ROOT) is None


def test_hook_recognises_a_workspace_by_layout_without_markers(tmp_path):
    plain = tmp_path / "ws"
    for sub in ("source", "working", "drawings"):
        (plain / sub).mkdir(parents=True)
    assert _decide(f"zip -r out.zip {plain}") is not None


def test_hook_emits_a_deny_decision_over_stdio(hook_workspace, monkeypatch,
                                               capsys):
    import io

    import no_zip_guard

    payload = json.dumps({
        "hook_event_name": "PreToolUse",
        "tool_name": "PowerShell",
        "tool_input": {"command": f"Compress-Archive {hook_workspace} o.zip"},
        "cwd": str(hook_workspace),
    })
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    assert no_zip_guard.main() == 0
    out = json.loads(capsys.readouterr().out)
    hook_out = out["hookSpecificOutput"]
    assert hook_out["hookEventName"] == "PreToolUse"
    assert hook_out["permissionDecision"] == "deny"
    assert "folder tree" in hook_out["permissionDecisionReason"]


def test_hook_stays_silent_on_allowed_commands(monkeypatch, capsys):
    import io

    import no_zip_guard

    payload = json.dumps({"tool_name": "Bash",
                          "tool_input": {"command": "ls -la"}, "cwd": "/tmp"})
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    assert no_zip_guard.main() == 0
    assert capsys.readouterr().out == ""


def test_hook_survives_garbage_input(monkeypatch, capsys):
    import io

    import no_zip_guard

    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert no_zip_guard.main() == 0
    assert capsys.readouterr().out == ""
