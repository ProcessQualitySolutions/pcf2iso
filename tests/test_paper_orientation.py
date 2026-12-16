"""Opt-in tabloid portrait preserves weld identity across the CLI workflows."""

import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def test_tabloid_portrait_cli_and_project_workflow(example_path, tmp_path):
    pytest.importorskip("fpdf")

    def run(script, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / script), *map(str, args)],
            cwd=tmp_path, check=True, capture_output=True, text=True,
        )

    def weld_rows(directory):
        with (directory / f"{example_path.stem}_welds.csv").open(newline="") as file:
            return list(csv.DictReader(file))

    loose = tmp_path / "loose"
    loose.mkdir()
    source = loose / example_path.name
    shutil.copyfile(example_path, source)
    run("render_iso.py", source, "--out-dir", tmp_path / "landscape")
    run("render_iso.py", source, "--paper", "tabloid-portrait",
        "--out-dir", tmp_path / "portrait")
    landscape, portrait = (weld_rows(tmp_path / name) for name in
                           ("landscape", "portrait"))
    for rows, size in ((landscape, (431.8, 279.4)),
                       (portrait, (279.4, 431.8))):
        assert rows
        assert {(float(r["page_width_mm"]), float(r["page_height_mm"]))
                for r in rows} == {size}
        assert all(0 < float(r["x_mm"]) < size[0] and
                   0 < float(r["y_mm"]) < size[1] for r in rows)

    xy_fields = {"page_width_mm", "page_height_mm", "x_mm", "y_mm"}
    def identity(rows):
        return [{k: v for k, v in row.items() if k not in xy_fields}
                for row in rows]

    assert identity(landscape) == identity(portrait)
    assert any((a["x_mm"], a["y_mm"]) != (b["x_mm"], b["y_mm"])
               for a, b in zip(landscape, portrait))

    job = tmp_path / "job"
    run("init_project.py", job, "--paper", "tabloid-portrait")
    assert json.loads((job / "project.json").read_text())["paper"] == "tabloid-portrait"
    project_source = job / "source" / example_path.name
    shutil.copyfile(example_path, project_source)
    run("process_pcf.py", project_source, "--json")
    assert weld_rows(job / "drawings") == portrait
