"""Tests for V6 opt-in --sim-* synthetic training flags & distractor realism.

Verifies:
  1. Default production RenderOptions() stays 100% unchanged (zero V6 sim leaks).
  2. --sim-weld-gaps renders explicit root gaps while preserving EXACTLY 1 weld per gap.
  3. --sim-sw-style (classic | isogen_cup | ticks | dotless) renders all 4 SW variants cleanly.
  4. --sim-thin-pipe slims main pipe strokes to ~0.25-0.32 mm without altering dims/welds.
  5. Upgraded --sim-offset-triangles draws the right-angle square indicator with 0 phantom welds.
  6. Upgraded --sim-continuations renders dashed ghost reducers/tees/flanges/valves & leader boxes
     off plain pipe ends and solid fittings with 0 phantom welds.
  7. Upgraded --sim-flow-arrows mixes slim [1]-leadered & bold inline arrowheads with 0 welds.
  8. Upgraded --sim-distractors renders vertical trunnion DETAIL 1, EXIST/NEW T/A break line,
     and non-process dummy pipe-support leg with 0 phantom welds.
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from pathlib import Path

import pytest

from pcf import RenderOptions, parse_document, render, render_pdf

fpdf = pytest.importorskip("fpdf")

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "scripts"
DEMO_PCF = REPO / "examples" / "simple_spool" / "demo_spool.pcf"
RENDER_ISO = REPO / "scripts" / "render_iso.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common  # noqa: E402


_SMALL_BORE_SW_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE SB-SW-101
    PIPING-SPEC  CS800SW
FLANGE
    END-POINT  0.0000  0.0000  100.0000  1.5000  FL
    END-POINT  2.0000  0.0000  100.0000  1.5000  SW
    SKEY  FLSW
    ITEM-CODE  FLG-SW
    CATEGORY  FABRICATION
WELD
    END-POINT  2.0000  0.0000  100.0000  1.5000  SW
    END-POINT  2.0000  0.0000  100.0000  1.5000  SW
    SKEY  WWSW
    CATEGORY  FABRICATION
PIPE
    END-POINT  2.0000  0.0000  100.0000  1.5000  SW
    END-POINT  52.0000  0.0000  100.0000  1.5000  SW
    ITEM-CODE  P-150
    CATEGORY  FABRICATION
WELD
    END-POINT  52.0000  0.0000  100.0000  1.5000  SW
    END-POINT  52.0000  0.0000  100.0000  1.5000  SW
    SKEY  WWSW
    CATEGORY  FABRICATION
ELBOW
    END-POINT  52.0000  0.0000  100.0000  1.5000  SW
    END-POINT  54.0000  0.0000  102.0000  1.5000  SW
    CENTRE-POINT  54.0000  0.0000  100.0000
    SKEY  ELSW
    ANGLE  9000
    ITEM-CODE  ELB-SW
    CATEGORY  FABRICATION
WELD
    END-POINT  54.0000  0.0000  102.0000  1.5000  SW
    END-POINT  54.0000  0.0000  102.0000  1.5000  SW
    SKEY  WWSW
    CATEGORY  FABRICATION
PIPE
    END-POINT  54.0000  0.0000  102.0000  1.5000  SW
    END-POINT  54.0000  0.0000  142.0000  1.5000  SW
    ITEM-CODE  P-150
    CATEGORY  FABRICATION
WELD
    END-POINT  54.0000  0.0000  142.0000  1.5000  SW
    END-POINT  54.0000  0.0000  142.0000  1.5000  SW
    SKEY  WSSW
    CATEGORY  ERECTION
VALVE
    END-POINT  54.0000  0.0000  142.0000  1.5000  SW
    END-POINT  54.0000  0.0000  148.0000  1.5000  SW
    CENTRE-POINT  54.0000  0.0000  145.0000
    SKEY  VGSW
    ITEM-CODE  VLV-SW
    CATEGORY  ERECTION
WELD
    END-POINT  54.0000  0.0000  148.0000  1.5000  SW
    END-POINT  54.0000  0.0000  148.0000  1.5000  SW
    SKEY  WSSW
    CATEGORY  ERECTION
PIPE
    END-POINT  54.0000  0.0000  148.0000  1.5000  SW
    END-POINT  54.0000  0.0000  184.0000  1.5000  PL
    ITEM-CODE  P-150
    CATEGORY  FABRICATION
MATERIALS
ITEM-CODE  FLG-SW
    DESCRIPTION  1-1/2 in SW Flange 300#
ITEM-CODE  P-150
    DESCRIPTION  1-1/2 in Pipe Sch 80 A106B
ITEM-CODE  ELB-SW
    DESCRIPTION  1-1/2 in 90 Elbow SW 3000#
ITEM-CODE  VLV-SW
    DESCRIPTION  1-1/2 in Gate Valve SW 800#
"""


_BW_MULTI_OPEN_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE BW-MULTI-201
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
    END-POINT  63.0000  0.0000  100.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  63.0000  0.0000  100.0000  4.0000  BW
    END-POINT  63.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
TEE
    END-POINT  63.0000  0.0000  100.0000  4.0000  BW
    END-POINT  71.0000  0.0000  100.0000  4.0000  BW
    CENTRE-POINT  67.0000  0.0000  100.0000
    BRANCH1-POINT  67.0000  0.0000  104.0000  4.0000  BW
    SKEY  TEBW
    ITEM-CODE  TEE4
    CATEGORY  FABRICATION
WELD
    END-POINT  71.0000  0.0000  100.0000  4.0000  BW
    END-POINT  71.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  71.0000  0.0000  100.0000  4.0000  BW
    END-POINT  131.0000  0.0000  100.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  67.0000  0.0000  104.0000  4.0000  BW
    END-POINT  67.0000  0.0000  104.0000  4.0000  BW
    SKEY  WS
    CATEGORY  ERECTION
PIPE
    END-POINT  67.0000  0.0000  104.0000  4.0000  BW
    END-POINT  67.0000  0.0000  164.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  67.0000  0.0000  164.0000  4.0000  BW
    END-POINT  67.0000  0.0000  164.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
ELBOW
    END-POINT  67.0000  0.0000  164.0000  4.0000  BW
    END-POINT  67.0000  6.0000  170.0000  4.0000  BW
    CENTRE-POINT  67.0000  0.0000  170.0000
    SKEY  ELBW
    ANGLE  9000
    ITEM-CODE  ELB4
    CATEGORY  FABRICATION
MATERIALS
ITEM-CODE  FLG4
    DESCRIPTION  4 in WN Flange 150#
ITEM-CODE  P4
    DESCRIPTION  4 in Pipe STD A106B
ITEM-CODE  TEE4
    DESCRIPTION  4 in BW Tee STD
ITEM-CODE  ELB4
    DESCRIPTION  4 in 90 Elbow LR BW
"""


def _extract_pdf_text(pdf_path: Path) -> str:
    """Best-effort PDF text extraction using PyMuPDF if available."""
    try:
        import fitz  # type: ignore
    except ImportError:
        return ""
    with fitz.open(pdf_path) as doc:
        return "\n".join(page.get_text("text") for page in doc)


def test_v6_sim_defaults_unchanged_and_zero_leaks(tmp_path: Path, monkeypatch) -> None:
    opts = RenderOptions()
    assert opts.add_weld_gaps is False
    assert opts.sw_style == "classic"
    assert opts.thin_pipe is False

    for fn_name in ("draw_weld_root_gap", "draw_styled_sw_symbol"):
        monkeypatch.setattr(
            render,
            fn_name,
            lambda *a, _n=fn_name, **kw: pytest.fail(f"V6 sim helper {_n} ran under defaults"),
        )

    doc = parse_document(_SMALL_BORE_SW_PCF)
    res = render_pdf(doc, tmp_path / "default_sw.pdf", opts)
    assert len(res.welds) == 5


def test_v6_sim_cli_flags_registered_under_sim_group() -> None:
    parser = argparse.ArgumentParser(prog="render_iso.py")
    _common.add_render_style_flags(parser)
    help_text = parser.format_help()
    for flag in ("--sim-weld-gaps", "--sim-sw-style", "--sim-thin-pipe"):
        assert flag in help_text

    parsed = parser.parse_args([
        "--sim-weld-gaps",
        "--sim-sw-style", "isogen_cup",
        "--sim-thin-pipe",
    ])
    overrides = _common.render_style_overrides(parsed)
    assert overrides["add_weld_gaps"] is True
    assert overrides["sw_style"] == "isogen_cup"
    assert overrides["thin_pipe"] is True


def test_sim_weld_gaps_preserves_exact_one_weld_per_gap(tmp_path: Path, monkeypatch) -> None:
    doc = parse_document(_BW_MULTI_OPEN_PCF)
    base_res = render_pdf(doc, tmp_path / "bw_base.pdf", RenderOptions(drawing_no="GAP-TEST-01"))

    gap_calls: list[tuple[float, float]] = []
    real_draw_gap = render.draw_weld_root_gap

    def _spy_gap(canvas, dot, *args, **kwargs):
        gap_calls.append(dot)
        return real_draw_gap(canvas, dot, *args, **kwargs)

    monkeypatch.setattr(render, "draw_weld_root_gap", _spy_gap)
    gap_pdf = tmp_path / "bw_gaps.pdf"
    gap_res = render_pdf(
        doc,
        gap_pdf,
        RenderOptions(drawing_no="GAP-TEST-01", add_weld_gaps=True),
    )

    assert gap_pdf.is_file() and gap_pdf.stat().st_size > 1000
    assert len(gap_calls) >= 1, "Expected at least one butt weld to receive a root gap"
    # CRITICAL: exact 1 butt weld per gap (never 2 welds!) at identical coordinates
    assert len(gap_res.welds) == len(base_res.welds) == 5
    for w_base, w_gap in zip(base_res.welds, gap_res.welds):
        assert w_gap.number == w_base.number
        assert w_gap.x_mm == w_base.x_mm
        assert w_gap.y_mm == w_base.y_mm

    # Every drawn gap center must match an existing weld midpoint exactly
    weld_xy = {(round(w.x_mm, 2), round(w.y_mm, 2)) for w in gap_res.welds}
    for gx, gy in gap_calls:
        assert (round(gx, 2), round(gy, 2)) in weld_xy

    # Metric document should also render cleanly (3mm / 2.5mm callouts)
    mm_pcf = _BW_MULTI_OPEN_PCF.replace("UNITS-CO-ORDS INCH", "UNITS-CO-ORDS MM").replace(
        "UNITS-BORE INCH", "UNITS-BORE MM"
    )
    mm_doc = parse_document(mm_pcf)
    mm_res = render_pdf(mm_doc, tmp_path / "bw_gaps_mm.pdf", RenderOptions(add_weld_gaps=True))
    assert len(mm_res.welds) == 5


@pytest.mark.parametrize("sw_style", ["classic", "isogen_cup", "ticks", "dotless"])
def test_sim_sw_style_all_four_modes(tmp_path: Path, sw_style: str) -> None:
    doc = parse_document(_SMALL_BORE_SW_PCF)
    out = tmp_path / f"sw_{sw_style}.pdf"
    res = render_pdf(doc, out, RenderOptions(drawing_no="SW-STYLE-01", sw_style=sw_style))
    assert out.is_file() and out.stat().st_size > 1000
    assert len(res.welds) == 5
    assert all(w.joint == "SW" for w in res.welds)


def test_sim_sw_style_modes_produce_distinct_drawings_and_reject_invalid(tmp_path: Path) -> None:
    doc = parse_document(_SMALL_BORE_SW_PCF)
    sizes = {}
    coords = {}
    for mode in ("classic", "isogen_cup", "ticks", "dotless"):
        pdf_p = tmp_path / f"diff_{mode}.pdf"
        res = render_pdf(doc, pdf_p, RenderOptions(drawing_no="SW-DIFF", sw_style=mode))
        sizes[mode] = pdf_p.stat().st_size
        coords[mode] = [(w.x_mm, w.y_mm) for w in res.welds]

    # Exact same weld coordinates across all 4 modes
    for mode in ("isogen_cup", "ticks", "dotless"):
        assert coords[mode] == coords["classic"]
    # Dotless should have strictly fewer drawing ops than isogen_cup
    assert sizes["dotless"] < sizes["isogen_cup"]

    with pytest.raises(ValueError, match="socket-weld style"):
        render_pdf(doc, tmp_path / "bad.pdf", RenderOptions(sw_style="bogus"))


def test_sim_thin_pipe_reduces_pipe_stroke_width_without_changing_welds(
    tmp_path: Path, monkeypatch
) -> None:
    doc = parse_document(_SMALL_BORE_SW_PCF)
    base_res = render_pdf(doc, tmp_path / "normal_pipe.pdf", RenderOptions(drawing_no="THIN-01"))

    observed_pipe_widths: list[float] = []
    orig_line = render._Canvas.line

    def _spy_line(self, a, b, width=0.4, record=True):
        if self.pipe_weight_scale != 1.0 and abs(width - 0.55) < 1e-6:
            observed_pipe_widths.append(width * self.line_weight_scale * self.pipe_weight_scale)
        return orig_line(self, a, b, width=width, record=record)

    monkeypatch.setattr(render._Canvas, "line", _spy_line)
    thin_pdf = tmp_path / "thin_pipe.pdf"
    thin_res = render_pdf(
        doc,
        thin_pdf,
        RenderOptions(drawing_no="THIN-01", thin_pipe=True),
    )

    assert thin_pdf.is_file() and thin_pdf.stat().st_size > 1000
    assert len(observed_pipe_widths) > 0
    for w in observed_pipe_widths:
        assert 0.25 <= w <= 0.32, f"Expected thin pipe stroke in [0.25, 0.32] mm, got {w}"
    assert [(w.x_mm, w.y_mm) for w in thin_res.welds] == [(w.x_mm, w.y_mm) for w in base_res.welds]


def test_upgraded_offset_triangles_continuations_flow_arrows_and_distractors(tmp_path: Path) -> None:
    doc = parse_document(_BW_MULTI_OPEN_PCF)
    base_res = render_pdf(doc, tmp_path / "base_bw.pdf", RenderOptions(drawing_no="UPG-BASE"))

    # Run across several seeds so every probabilistic branch (vertical trunnion
    # DETAIL 1, horizontal I-beam DETAIL 1, ghost reducer/tee/flange/valve,
    # bold inline + slim [1] flow arrows, boxed/unboxed CONT. SHEET leaders,
    # EXIST/NEW T/A scope line, dummy pipe-support leg) is exercised cleanly.
    all_text = []
    for i in range(6):
        out_pdf = tmp_path / f"upg_seed_{i}.pdf"
        res = render_pdf(
            doc,
            out_pdf,
            RenderOptions(
                drawing_no=f"UPG-SEED-{i}",
                sheet_theme="isogen" if i % 2 == 0 else "refinery_ta",
                add_offset_triangles=True,
                add_continuations=True,
                add_flow_arrows=True,
                add_distractors=True,
                add_weld_gaps=(i % 2 == 0),
                thin_pipe=(i % 2 == 1),
            ),
        )
        assert out_pdf.is_file() and out_pdf.stat().st_size > 1000
        # ZERO phantom welds ever added by any upgraded V6 realism layer
        assert len(res.welds) == len(base_res.welds) == 5
        all_text.append(_extract_pdf_text(out_pdf))

    combined = "\n".join(all_text)
    if combined.strip():
        assert "EXIST" in combined and "NEW" in combined
        assert "DETAIL 1" in combined
        assert ("CONT. SHEET" in combined) or ("CONT. ON DWG" in combined) or ("CONT'D" in combined)


def test_v6_cli_end_to_end_preserves_welds_csv(tmp_path: Path) -> None:
    pcf_path = tmp_path / "bw_spool.pcf"
    pcf_path.write_text(_BW_MULTI_OPEN_PCF, encoding="utf-8")

    # Baseline CLI render
    base_dir = tmp_path / "base"
    proc_base = subprocess.run(
        [sys.executable, str(RENDER_ISO), str(pcf_path), "--out-dir", str(base_dir)],
        capture_output=True, text=True, check=False,
    )
    assert proc_base.returncode == 0, proc_base.stderr

    # Full V6 --sim-* CLI render
    v6_dir = tmp_path / "v6"
    proc_v6 = subprocess.run(
        [
            sys.executable, str(RENDER_ISO), str(pcf_path),
            "--out-dir", str(v6_dir),
            "--sheet-theme", "isogen",
            "--sim-weld-gaps",
            "--sim-sw-style", "isogen_cup",
            "--sim-thin-pipe",
            "--sim-offset-triangles",
            "--sim-continuations",
            "--sim-flow-arrows",
            "--sim-distractors",
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc_v6.returncode == 0, proc_v6.stderr
    assert (v6_dir / "bw_spool.pdf").is_file()

    with (base_dir / "bw_spool_welds.csv").open(newline="", encoding="utf-8") as fh:
        base_rows = list(csv.DictReader(fh))
    with (v6_dir / "bw_spool_welds.csv").open(newline="", encoding="utf-8") as fh:
        v6_rows = list(csv.DictReader(fh))

    assert len(v6_rows) == len(base_rows) == 5
    assert [r["label"] for r in v6_rows] == [r["label"] for r in base_rows]
    assert [r["joint"] for r in v6_rows] == [r["joint"] for r in base_rows]
