"""Release-gate smoke test for package.py and the unpacked .skill distribution."""

from __future__ import annotations

import importlib.util
import sys
import zipfile
from pathlib import Path

import pytest

fpdf = pytest.importorskip("fpdf")

REPO = Path(__file__).resolve().parents[1]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_package_builds_clean_skill_archive_and_unpacked_cli_runs(tmp_path: Path, monkeypatch):
    """package.py produces a valid .skill archive with all required files,
    no excluded artifacts, and working CLI entrypoints once unpacked."""
    packager = _load_module("pcf_packager", REPO / "package.py")
    skill_archive = tmp_path / "pcf2isometric.skill"
    packager.build(skill_archive)

    assert skill_archive.is_file() and skill_archive.stat().st_size > 10_000

    with zipfile.ZipFile(skill_archive, "r") as zf:
        names = set(zf.namelist())
        assert all(n.startswith("pcf2isometric/") for n in names)

        # Required core files, scripts, references, and guard hook must exist.
        for required in (
            "pcf2isometric/SKILL.md",
            "pcf2isometric/src/pcf/__init__.py",
            "pcf2isometric/src/pcf/flow.py",
            "pcf2isometric/src/pcf/render.py",
            "pcf2isometric/scripts/_common.py",
            "pcf2isometric/scripts/render_iso.py",
            "pcf2isometric/scripts/process_pcf.py",
            "pcf2isometric/references/pcf_standard_audit.md",
            "pcf2isometric/hooks/no_zip_guard.py",
            "pcf2isometric/examples/simple_spool/demo_spool.pcf",
        ):
            assert required in names, f"missing from .skill archive: {required}"

        # Excluded junk must never leak into the distributable archive.
        for name in names:
            assert not name.endswith(".pdf"), f"PDF leaked into archive: {name}"
            assert not name.endswith(".skill"), f"nested .skill in archive: {name}"
            assert "__pycache__" not in name
            assert "/.git/" not in name
            assert not name.endswith("/package.py")

        unpack_dir = tmp_path / "unpacked"
        zf.extractall(unpack_dir)

    skill_root = unpack_dir / "pcf2isometric"
    assert (skill_root / "SKILL.md").is_file()

    # Execute the unpacked render_iso.py entrypoint end-to-end on the bundled demo PCF.
    unpacked_scripts = str(skill_root / "scripts")
    monkeypatch.syspath_prepend(unpacked_scripts)
    render_iso = _load_module("unpacked_render_iso", skill_root / "scripts" / "render_iso.py")

    out_dir = tmp_path / "rendered"
    rc = render_iso.main([
        str(skill_root / "examples" / "simple_spool" / "demo_spool.pcf"),
        "--out-dir",
        str(out_dir),
        "--no-continuations",
    ])
    assert rc == 0
    assert (out_dir / "demo_spool.pdf").is_file()
    assert (out_dir / "demo_spool_welds.csv").is_file()
    assert (out_dir / "demo_spool_bom.csv").is_file()
    assert (out_dir / "demo_spool_cuts.csv").is_file()
    assert (out_dir / "demo_spool.dims.json").is_file()
