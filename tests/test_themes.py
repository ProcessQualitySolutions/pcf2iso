"""Tests for opt-in pcf2iso sheet themes, weld-mark styles, clutter, redlines, and viewport scaling."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from pcf import RenderOptions, parse_document, render_pdf

REPO = Path(__file__).resolve().parents[1]
DEMO_PCF = REPO / "examples" / "simple_spool" / "demo_spool.pcf"
RENDER_ISO = REPO / "scripts" / "render_iso.py"


@pytest.mark.parametrize("theme", [
    "classic", "isogen", "refinery_ta", "euro_grid",
    "simplified_redliner", "hand_drawn_grid",
])
def test_sheet_themes_render_and_capture_welds(tmp_path: Path, theme: str) -> None:
    doc = parse_document(DEMO_PCF.read_text(encoding="utf-8"), source_path=str(DEMO_PCF))
    out = tmp_path / f"demo_{theme}.pdf"
    res = render_pdf(
        doc,
        out,
        RenderOptions(
            sheet_theme=theme,
            bom_side="left" if theme == "isogen" else "right",
            ink_color="red" if theme == "simplified_redliner" else "black",
            color_cad_layers=(theme == "refinery_ta"),
            show_weld_summary=(theme == "classic"),
            show_cut_table=(theme == "classic"),
            add_clutter=(theme != "classic"),
            add_pipe_supports=(theme in ("euro_grid", "isogen")),
            add_distractors=(theme == "euro_grid"),
            add_redlines=(theme == "refinery_ta"),
            line_weight_scale=0.70 if theme == "euro_grid" else 1.0,
        ),
    )
    assert out.is_file() and out.stat().st_size > 1000
    assert len(res.welds) > 0
    for w in res.welds:
        assert 0.0 < w.x_mm < res.page_width_mm
        assert 0.0 < w.y_mm < res.page_height_mm


@pytest.mark.parametrize("style", ["default", "small_dot", "tick", "square", "x_mark"])
def test_weld_mark_styles(tmp_path: Path, style: str) -> None:
    doc = parse_document(DEMO_PCF.read_text(encoding="utf-8"), source_path=str(DEMO_PCF))
    out = tmp_path / f"style_{style}.pdf"
    res = render_pdf(doc, out, RenderOptions(weld_mark_style=style))
    assert out.is_file()
    assert len(res.welds) > 0


def test_spool_scale_and_offset_shift_weld_coordinates(tmp_path: Path) -> None:
    doc = parse_document(DEMO_PCF.read_text(encoding="utf-8"), source_path=str(DEMO_PCF))
    res_base = render_pdf(doc, tmp_path / "base.pdf", RenderOptions())
    res_shifted = render_pdf(
        doc,
        tmp_path / "shifted.pdf",
        RenderOptions(spool_scale=0.65, spool_offset_x=-0.18, spool_offset_y=0.12),
    )
    assert len(res_base.welds) == len(res_shifted.welds)
    # Center of mass must shift left/down as requested
    mean_x_base = sum(w.x_mm for w in res_base.welds) / len(res_base.welds)
    mean_x_shift = sum(w.x_mm for w in res_shifted.welds) / len(res_shifted.welds)
    assert mean_x_shift < mean_x_base - 10.0


def test_cli_flags_end_to_end(tmp_path: Path) -> None:
    cmd = [
        sys.executable,
        str(RENDER_ISO),
        str(DEMO_PCF),
        "--out-dir",
        str(tmp_path),
        "--sheet-theme",
        "isogen",
        "--weld-mark-style",
        "small_dot",
        "--hide-weld-summary",
        "--hide-cut-table",
        "--add-clutter",
        "--add-redlines",
        "--line-weight-scale",
        "0.75",
        "--spool-scale",
        "0.85",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "demo_spool.pdf").is_file()
    assert (tmp_path / "demo_spool_welds.csv").is_file()


def test_v4_opt_in_flags_preserve_weld_count(tmp_path: Path) -> None:
    doc = parse_document(DEMO_PCF.read_text(encoding="utf-8"), source_path=str(DEMO_PCF))
    res_classic = render_pdf(doc, tmp_path / "classic.pdf", RenderOptions())
    res_v4 = render_pdf(
        doc,
        tmp_path / "v4.pdf",
        RenderOptions(
            sheet_theme="euro_grid",
            add_pipe_supports=True,
            add_flow_arrows=True,
            add_continuations=True,
            add_insulation=True,
            add_offset_triangles=True,
            add_distractors=True,
            heavy_dim_arrows=True,
            blank_bom=True,
            show_weld_summary=False,
        ),
    )
    assert (tmp_path / "v4.pdf").is_file()
    # Non-weld realism overlays must never alter ground-truth weld counts
    assert len(res_v4.welds) == len(res_classic.welds)
