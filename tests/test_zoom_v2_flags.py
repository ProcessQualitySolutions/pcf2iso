"""Tests for weldpoint-4b-zoom-v2 opt-in flags & exact distractor coordinate export.

Verifies:
  1. Default production RenderOptions() stays 100% unchanged (zero hooks invoked,
     no _distractors.json emitted unless requested).
  2. Exact distractor coordinate export across all 8 distractor kinds:
     flow_arrow, pipe_support, valve_center, inline_tag, scope_line,
     dim_arrow, straight_pipe_mid, bare_continuation -- in width-normalized
     1000-unit canvas coords matching welds, with zero weld collisions.
  3. flange_tieins captures boundary/tie-in flange welds accurately.
  4. --sim-tiein-flange-style (default | thin_bar_dotless | mustang_bolted)
     renders crisp thin double-bar flanges, F# G# B# & TP-## / CONN. TO /
     CONT. ON callouts, suppresses flange weld dots in thin_bar_dotless, and
     preserves exact weld coordinates.
  5. --degrade-no-weld-dots cleanly hides BOTH BW weld dots AND SW socket
     brackets/ticks across small-bore SW nipples, olets, reducers, and flanges
     while preserving exact ground-truth welds.
  6. Flanged gate/ball/plug valves keep valve_center cleanly distinct from
     mating flange welds.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from pcf import (
    DISTRACTOR_KINDS,
    TIEIN_FLANGE_STYLES,
    RenderOptions,
    build_distractors_payload,
    build_zipmap_document,
    parse_document,
    render,
    render_pdf,
)

fpdf = pytest.importorskip("fpdf")

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "scripts"
RENDER_ISO = SCRIPTS_DIR / "render_iso.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common  # noqa: E402


_ZOOM_V2_RICH_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ZV2-TIEIN-301
    PIPING-SPEC  CS150
FLANGE
    END-POINT  0.0000  0.0000  100.0000  4.0000  FL
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    SKEY  FLWN
    ITEM-CODE  FLG4
    CATEGORY  FABRICATION
WELD
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
FLANGE
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    END-POINT  106.0000  0.0000  100.0000  4.0000  FL
    SKEY  FLWN
    ITEM-CODE  FLG4
    CATEGORY  FABRICATION
VALVE
    END-POINT  106.0000  0.0000  100.0000  4.0000  FL
    END-POINT  115.0000  0.0000  100.0000  4.0000  FL
    CENTRE-POINT  110.5000  0.0000  100.0000
    SKEY  VPFL
    ITEM-CODE  VLV-PLUG
    CATEGORY  ERECTION
FLANGE
    END-POINT  115.0000  0.0000  100.0000  4.0000  FL
    END-POINT  118.0000  0.0000  100.0000  4.0000  BW
    SKEY  FLWN
    ITEM-CODE  FLG4
    CATEGORY  FABRICATION
WELD
    END-POINT  118.0000  0.0000  100.0000  4.0000  BW
    END-POINT  118.0000  0.0000  100.0000  4.0000  BW
    SKEY  WS
    CATEGORY  ERECTION
PIPE
    END-POINT  118.0000  0.0000  100.0000  4.0000  BW
    END-POINT  218.0000  0.0000  100.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  218.0000  0.0000  100.0000  4.0000  BW
    END-POINT  218.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
ELBOW
    END-POINT  218.0000  0.0000  100.0000  4.0000  BW
    END-POINT  224.0000  0.0000  106.0000  4.0000  BW
    CENTRE-POINT  224.0000  0.0000  100.0000
    SKEY  ELBW
    ANGLE  9000
    ITEM-CODE  ELB4
    CATEGORY  FABRICATION
WELD
    END-POINT  224.0000  0.0000  106.0000  4.0000  BW
    END-POINT  224.0000  0.0000  106.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  224.0000  0.0000  106.0000  4.0000  BW
    END-POINT  224.0000  0.0000  196.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  224.0000  0.0000  196.0000  4.0000  BW
    END-POINT  224.0000  0.0000  196.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
FLANGE
    END-POINT  224.0000  0.0000  196.0000  4.0000  BW
    END-POINT  224.0000  0.0000  199.0000  4.0000  FL
    SKEY  FLWN
    ITEM-CODE  FLG4
    CATEGORY  FABRICATION
VALVE
    END-POINT  224.0000  0.0000  199.0000  4.0000  FL
    END-POINT  224.0000  0.0000  208.0000  4.0000  FL
    CENTRE-POINT  224.0000  0.0000  203.5000
    SKEY  VBFL
    ITEM-CODE  VLV-BALL
    CATEGORY  ERECTION
FLANGE
    END-POINT  224.0000  0.0000  208.0000  4.0000  FL
    END-POINT  224.0000  0.0000  211.0000  4.0000  BW
    SKEY  FLWN
    ITEM-CODE  FLG4
    CATEGORY  FABRICATION
WELD
    END-POINT  224.0000  0.0000  211.0000  4.0000  BW
    END-POINT  224.0000  0.0000  211.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  224.0000  0.0000  211.0000  4.0000  BW
    END-POINT  224.0000  0.0000  291.0000  4.0000  PL
    ITEM-CODE  P4
    CATEGORY  FABRICATION
MATERIALS
ITEM-CODE  FLG4
    DESCRIPTION  4 in WN Flange 150# A105
ITEM-CODE  P4
    DESCRIPTION  4 in Pipe STD A106B
ITEM-CODE  ELB4
    DESCRIPTION  4 in 90 Elbow LR BW
ITEM-CODE  VLV-PLUG
    DESCRIPTION  4 in Plug Valve FL 150#
ITEM-CODE  VLV-BALL
    DESCRIPTION  4 in Ball Valve FL 150#
"""


_MIXED_SW_BW_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ZV2-SWBW-501
    PIPING-SPEC  CS800SW
FLANGE
    END-POINT  0.0000  0.0000  100.0000  2.0000  FL
    END-POINT  2.5000  0.0000  100.0000  2.0000  BW
    SKEY  FLWN
    ITEM-CODE  FLG2
    CATEGORY  FABRICATION
WELD
    END-POINT  2.5000  0.0000  100.0000  2.0000  BW
    END-POINT  2.5000  0.0000  100.0000  2.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  2.5000  0.0000  100.0000  2.0000  BW
    END-POINT  62.5000  0.0000  100.0000  2.0000  BW
    ITEM-CODE  P2
    CATEGORY  FABRICATION
OLET
    CENTRE-POINT  32.5000  0.0000  100.0000  2.0000
    BRANCH1-POINT  32.5000  0.0000  103.0000  0.7500  SW
    SKEY  SKSW
    ITEM-CODE  SOL075
    CATEGORY  FABRICATION
WELD
    END-POINT  32.5000  0.0000  100.0000  0.7500
    END-POINT  32.5000  0.0000  100.0000  0.7500
    SKEY  WW
    CATEGORY  FABRICATION
WELD
    END-POINT  32.5000  0.0000  103.0000  0.7500  SW
    END-POINT  32.5000  0.0000  103.0000  0.7500  SW
    SKEY  WWSW
    CATEGORY  FABRICATION
PIPE
    END-POINT  32.5000  0.0000  103.0000  0.7500  SW
    END-POINT  32.5000  0.0000  109.0000  0.7500  SW
    ITEM-CODE  NIP075
    CATEGORY  FABRICATION
WELD
    END-POINT  32.5000  0.0000  109.0000  0.7500  SW
    END-POINT  32.5000  0.0000  109.0000  0.7500  SW
    SKEY  WSSW
    CATEGORY  ERECTION
VALVE
    END-POINT  32.5000  0.0000  109.0000  0.7500  SW
    END-POINT  32.5000  0.0000  114.0000  0.7500  SW
    CENTRE-POINT  32.5000  0.0000  111.5000
    SKEY  VGSW
    ITEM-CODE  VLV075
    CATEGORY  ERECTION
WELD
    END-POINT  32.5000  0.0000  114.0000  0.7500  SW
    END-POINT  32.5000  0.0000  114.0000  0.7500  SW
    SKEY  WSSW
    CATEGORY  ERECTION
FLANGE
    END-POINT  32.5000  0.0000  114.0000  0.7500  SW
    END-POINT  32.5000  0.0000  116.0000  0.7500  FL
    SKEY  FLSW
    ITEM-CODE  FLG075
    CATEGORY  FABRICATION
WELD
    END-POINT  62.5000  0.0000  100.0000  2.0000  BW
    END-POINT  62.5000  0.0000  100.0000  2.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
REDUCER-CONCENTRIC
    END-POINT  62.5000  0.0000  100.0000  2.0000  BW
    END-POINT  66.0000  0.0000  100.0000  1.0000  SW
    SKEY  RCBW
    ITEM-CODE  RED21
    CATEGORY  FABRICATION
WELD
    END-POINT  66.0000  0.0000  100.0000  1.0000  SW
    END-POINT  66.0000  0.0000  100.0000  1.0000  SW
    SKEY  WWSW
    CATEGORY  FABRICATION
PIPE
    END-POINT  66.0000  0.0000  100.0000  1.0000  SW
    END-POINT  106.0000  0.0000  100.0000  1.0000  PL
    ITEM-CODE  P1
    CATEGORY  FABRICATION
MATERIALS
ITEM-CODE  FLG2
    DESCRIPTION  2 in WN Flange 150#
ITEM-CODE  P2
    DESCRIPTION  2 in Pipe Sch 80 A106B
ITEM-CODE  SOL075
    DESCRIPTION  3/4 in Sockolet 3000#
ITEM-CODE  NIP075
    DESCRIPTION  3/4 in Pipe Nipple 6 in Sch 80
ITEM-CODE  VLV075
    DESCRIPTION  3/4 in Gate Valve SW 800#
ITEM-CODE  FLG075
    DESCRIPTION  3/4 in SW Flange 300#
ITEM-CODE  RED21
    DESCRIPTION  2 x 1 in Concentric Reducer
ITEM-CODE  P1
    DESCRIPTION  1 in Pipe Sch 80 A106B
"""


def _extract_pdf_text(pdf_path: Path) -> str:
    try:
        import fitz  # type: ignore
    except ImportError:
        return ""
    with fitz.open(pdf_path) as doc:
        return "\n".join(page.get_text("text") for page in doc)


def test_zoom_v2_defaults_unchanged_and_zero_leaks(tmp_path: Path, monkeypatch) -> None:
    opts = RenderOptions()
    assert opts.tiein_flange_style == "default"
    assert opts.degrade_no_weld_dots is False

    for fn_name in ("draw_styled_tiein_flange", "draw_tiein_flange_annotations"):
        monkeypatch.setattr(
            render,
            fn_name,
            lambda *a, _n=fn_name, **kw: pytest.fail(f"Zoom-v2 helper {_n} ran under defaults"),
        )

    doc = parse_document(_ZOOM_V2_RICH_PCF)
    res = render_pdf(doc, tmp_path / "default.pdf", opts)
    assert len(res.welds) == 7
    # Distractors & flange_tieins are always populated on RenderResult even under defaults
    assert len(res.distractors) > 0
    assert len(res.flange_tieins) == 1


def test_zoom_v2_cli_flags_registered() -> None:
    parser = argparse.ArgumentParser(prog="render_iso.py")
    _common.add_render_style_flags(parser)
    help_text = parser.format_help()
    for flag in ("--sim-tiein-flange-style", "--degrade-no-weld-dots", "--sim-emit-distractors"):
        assert flag in help_text

    parsed = parser.parse_args([
        "--sim-tiein-flange-style", "thin_bar_dotless",
        "--degrade-no-weld-dots",
        "--emit-distractors",
    ])
    overrides = _common.render_style_overrides(parsed)
    assert overrides["tiein_flange_style"] == "thin_bar_dotless"
    assert overrides["degrade_no_weld_dots"] is True
    assert parsed.emit_distractors is True


def test_distractors_all_eight_kinds_valid_coords_and_no_weld_collisions(tmp_path: Path) -> None:
    doc = parse_document(_ZOOM_V2_RICH_PCF)
    res = render_pdf(
        doc,
        tmp_path / "rich_distractors.pdf",
        RenderOptions(
            drawing_no="ZV2-DIST-01",
            sheet_theme="isogen",
            add_pipe_supports=True,
            add_flow_arrows=True,
            add_continuations=True,
            add_distractors=True,
            heavy_dim_arrows=True,
            tiein_flange_style="mustang_bolted",
        ),
    )

    assert len(res.welds) == 7
    norm_scale = 1000.0 / float(res.page_width_mm)
    weld_norm = [(round(w.x_mm * norm_scale, 2), round(w.y_mm * norm_scale, 2)) for w in res.welds]

    kinds_seen = {d.kind for d in res.distractors}
    assert kinds_seen == set(DISTRACTOR_KINDS), f"Missing distractor kinds: {set(DISTRACTOR_KINDS) - kinds_seen}"

    # Verify coordinate convention & zero collision with true welds
    min_clear = {"straight_pipe_mid": 35.0, "bare_continuation": 10.0, "valve_center": 4.0}
    for d in res.distractors:
        assert d.kind in DISTRACTOR_KINDS
        assert 0.0 <= d.x_mm <= res.page_width_mm
        assert 0.0 <= d.y_mm <= res.page_height_mm
        assert abs(d.x - round(d.x_mm * norm_scale, 2)) <= 0.05
        assert abs(d.y - round(d.y_mm * norm_scale, 2)) <= 0.05
        min_d = min(math.hypot(d.x - wx, d.y - wy) for wx, wy in weld_norm)
        assert min_d >= min_clear.get(d.kind, 6.0) - 0.05, (
            f"Distractor {d.kind}({d.subtype}) at ({d.x}, {d.y}) collided with weld (dist={min_d:.2f})"
        )

    # Flanged plug + ball valves must both report distinct valve_center distractors
    valve_centers = [d for d in res.distractors if d.kind == "valve_center"]
    assert len(valve_centers) == 2
    assert {v.subtype for v in valve_centers} == {"PLUG", "BALL"}

    # Tie-in flange boundary weld (the open WN flange at x=0, y=0, z=100) must be captured
    assert len(res.flange_tieins) == 1
    ti = res.flange_tieins[0]
    assert ti.reason == "open_flange_boundary"
    assert ti.weld_number == 1
    w1 = res.welds[0]
    assert ti.x_mm == w1.x_mm and ti.y_mm == w1.y_mm
    assert ti.x == round(w1.x_mm * norm_scale, 2)
    assert ti.y == round(w1.y_mm * norm_scale, 2)

    # Payload helper matches RenderResult
    payload = build_distractors_payload(res)
    assert payload["coord_system"] == "width_normalized_1000"
    assert payload["norm_width"] == 1000.0
    assert len(payload["welds"]) == len(res.welds)
    assert len(payload["distractors"]) == len(res.distractors)
    assert len(payload["flange_tieins"]) == len(res.flange_tieins)


@pytest.mark.parametrize("style", list(TIEIN_FLANGE_STYLES))
def test_tiein_flange_style_modes_and_dotless_suppression(
    tmp_path: Path, style: str, monkeypatch
) -> None:
    doc = parse_document(_ZOOM_V2_RICH_PCF)
    base_res = render_pdf(doc, tmp_path / "base.pdf", RenderOptions(drawing_no="TIEIN-BASE"))

    drawn_weld_dots: list[tuple[float, float]] = []
    orig_draw_weld = render._draw_weld_symbol

    def _spy_draw_weld(canvas, proj, weld, dot, *args, **kwargs):
        drawn_weld_dots.append(dot)
        return orig_draw_weld(canvas, proj, weld, dot, *args, **kwargs)

    monkeypatch.setattr(render, "_draw_weld_symbol", _spy_draw_weld)

    out_pdf = tmp_path / f"tiein_{style}.pdf"
    res = render_pdf(
        doc,
        out_pdf,
        RenderOptions(drawing_no="TIEIN-BASE", tiein_flange_style=style),
    )
    assert out_pdf.is_file() and out_pdf.stat().st_size > 1200
    assert len(res.welds) == len(base_res.welds) == 7
    assert [(w.x_mm, w.y_mm) for w in res.welds] == [(w.x_mm, w.y_mm) for w in base_res.welds]

    # Rich PCF has 5 flange welds (1 boundary WN flange + 4 valve-mating WN flanges) and 2 elbow welds
    if style in ("thin_bar_dotless", "mustang_cone"):
        assert len(drawn_weld_dots) == 2, f"{style} must suppress all flange weld dots"
    else:
        assert len(drawn_weld_dots) == 7

    if style != "default":
        text = _extract_pdf_text(out_pdf).upper()
        if text.strip():
            assert ("F3" in text or "F4" in text or "F5" in text or "F7" in text or "F10" in text)
            assert ("TP-" in text) or ("CONN. TO" in text) or ("CONT. ON" in text)


def test_tiein_flange_style_rejects_invalid(tmp_path: Path) -> None:
    doc = parse_document(_ZOOM_V2_RICH_PCF)
    with pytest.raises(ValueError, match="tie-in flange style"):
        render_pdf(doc, tmp_path / "bad.pdf", RenderOptions(tiein_flange_style="bogus"))


def test_degrade_no_weld_dots_hides_both_bw_dots_and_sw_ticks(
    tmp_path: Path, monkeypatch
) -> None:
    doc = parse_document(_MIXED_SW_BW_PCF)
    base_pdf = tmp_path / "mixed_base.pdf"
    base_res = render_pdf(doc, base_pdf, RenderOptions(drawing_no="SWBW-01"))
    assert len(base_res.welds) == 7
    assert any(w.joint == "BW" for w in base_res.welds)
    assert any(w.joint == "SW" for w in base_res.welds)

    # Ensure neither _draw_weld_symbol nor draw_weld_root_gap is called when degrade_no_weld_dots=True
    monkeypatch.setattr(
        render,
        "_draw_weld_symbol",
        lambda *a, **kw: pytest.fail("_draw_weld_symbol ran under degrade_no_weld_dots=True"),
    )
    monkeypatch.setattr(
        render,
        "draw_weld_root_gap",
        lambda *a, **kw: pytest.fail("draw_weld_root_gap ran under degrade_no_weld_dots=True"),
    )

    deg_pdf = tmp_path / "mixed_nodots.pdf"
    deg_res = render_pdf(
        doc,
        deg_pdf,
        RenderOptions(
            drawing_no="SWBW-01",
            degrade_no_weld_dots=True,
            add_weld_gaps=True,
            sw_style="isogen_cup",
            tiein_flange_style="mustang_bolted",
        ),
    )
    assert deg_pdf.is_file() and deg_pdf.stat().st_size > 1000
    assert len(deg_res.welds) == len(base_res.welds) == 7
    assert [(w.x_mm, w.y_mm) for w in deg_res.welds] == [(w.x_mm, w.y_mm) for w in base_res.welds]
    # Both boundary flanges (2" WN flange and 3/4" SW flange) captured in flange_tieins
    assert len(deg_res.flange_tieins) == 2


def test_cli_emit_distractors_and_zipmap_opt_in(tmp_path: Path) -> None:
    pcf_path = tmp_path / "rich.pcf"
    pcf_path.write_text(_ZOOM_V2_RICH_PCF, encoding="utf-8")

    # Default CLI run must NOT emit _distractors.json
    base_dir = tmp_path / "base"
    proc_base = subprocess.run(
        [sys.executable, str(RENDER_ISO), str(pcf_path), "--out-dir", str(base_dir)],
        capture_output=True, text=True, check=False,
    )
    assert proc_base.returncode == 0, proc_base.stderr
    assert not (base_dir / "rich_distractors.json").exists()

    # Opt-in CLI run with --sim-emit-distractors + --sim-tiein-flange-style + --degrade-no-weld-dots
    v2_dir = tmp_path / "v2"
    proc_v2 = subprocess.run(
        [
            sys.executable, str(RENDER_ISO), str(pcf_path),
            "--out-dir", str(v2_dir),
            "--sheet-theme", "isogen",
            "--sim-tiein-flange-style", "thin_bar_dotless",
            "--degrade-no-weld-dots",
            "--sim-pipe-supports",
            "--sim-flow-arrows",
            "--sim-continuations",
            "--sim-distractors",
            "--heavy-dim-arrows",
            "--sim-emit-distractors",
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc_v2.returncode == 0, proc_v2.stderr
    dist_path = v2_dir / "rich_distractors.json"
    assert dist_path.is_file()

    payload = json.loads(dist_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "pcf2iso-distractors-v1"
    assert payload["coord_system"] == "width_normalized_1000"
    assert len(payload["welds"]) == 7
    assert {d["kind"] for d in payload["distractors"]} == set(DISTRACTOR_KINDS)
    assert len(payload["flange_tieins"]) == 1

    with (base_dir / "rich_welds.csv").open(newline="", encoding="utf-8") as fh:
        base_rows = list(csv.DictReader(fh))
    with (v2_dir / "rich_welds.csv").open(newline="", encoding="utf-8") as fh:
        v2_rows = list(csv.DictReader(fh))
    assert len(v2_rows) == len(base_rows) == 7
    assert [(r["label"], r["joint"]) for r in v2_rows] == [(r["label"], r["joint"]) for r in base_rows]

    # Zipmap include_distractors=False (default) vs True
    doc = parse_document(_ZOOM_V2_RICH_PCF)
    pdf_p = tmp_path / "zm_test.pdf"
    res = render_pdf(doc, pdf_p, RenderOptions(drawing_no="ZM-DIST-01"))
    zm_default = build_zipmap_document(pdf_p, res, doc, dpi=96)
    assert "distractors" not in zm_default["extracted_data"]
    zm_with = build_zipmap_document(pdf_p, res, doc, dpi=96, include_distractors=True)
    assert len(zm_with["extracted_data"]["distractors"]) == len(res.distractors)
    assert len(zm_with["extracted_data"]["flange_tieins"]) == len(res.flange_tieins)
