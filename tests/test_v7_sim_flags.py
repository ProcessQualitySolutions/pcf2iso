"""Tests for V7 opt-in --sim-* real-world realism upgrades.

Verifies:
  1. Default RenderOptions() remains 100% untouched (font_style="helvetica", zero hooks).
  2. --sim-font-style (helvetica | shx_cad | hand_draft | condensed) registers TTFs cleanly
     and falls back gracefully to Helvetica / Courier / Courier Italic when TTFs are absent.
  3. Upgraded --sim-pipe-supports mixes all 5 real-world styles (twin_bar, t_shoe,
     ubolt_guide, trunnion, clevis_hanger) with 0 phantom welds.
  4. Upgraded --sim-flow-arrows mixes all 5 real-world styles (tiny_inline, bold_inline,
     open_chevron, offset_parallel, slim_leadered) with 0 phantom welds.
  5. Split SHOP MATERIAL / FIELD MATERIAL (and field-erected ERECTION ITEMS) BOM in
     isogen & refinery_ta themes preserves 100% of original BOM rows (zero rows dropped).
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from pathlib import Path

import pytest

from pcf import RenderOptions, parse_document, render, render_pdf
from pcf import themes

fpdf = pytest.importorskip("fpdf")

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "scripts"
RENDER_ISO = REPO / "scripts" / "render_iso.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common  # noqa: E402


_MULTI_RUN_SPOOL_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE V7-REALISM-401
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
    END-POINT  83.0000  0.0000  100.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  83.0000  0.0000  100.0000  4.0000  BW
    END-POINT  83.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
ELBOW
    END-POINT  83.0000  0.0000  100.0000  4.0000  BW
    END-POINT  89.0000  0.0000  106.0000  4.0000  BW
    CENTRE-POINT  89.0000  0.0000  100.0000
    SKEY  ELBW
    ANGLE  9000
    ITEM-CODE  ELB4
    CATEGORY  FABRICATION
WELD
    END-POINT  89.0000  0.0000  106.0000  4.0000  BW
    END-POINT  89.0000  0.0000  106.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  89.0000  0.0000  106.0000  4.0000  BW
    END-POINT  89.0000  0.0000  186.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  89.0000  0.0000  186.0000  4.0000  BW
    END-POINT  89.0000  0.0000  186.0000  4.0000  BW
    SKEY  WS
    CATEGORY  ERECTION
TEE
    END-POINT  89.0000  0.0000  186.0000  4.0000  BW
    END-POINT  89.0000  0.0000  194.0000  4.0000  BW
    CENTRE-POINT  89.0000  0.0000  190.0000
    BRANCH1-POINT  89.0000  4.0000  190.0000  4.0000  BW
    SKEY  TEBW
    ITEM-CODE  TEE4
    CATEGORY  FABRICATION
WELD
    END-POINT  89.0000  4.0000  190.0000  4.0000  BW
    END-POINT  89.0000  4.0000  190.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  89.0000  4.0000  190.0000  4.0000  BW
    END-POINT  89.0000  84.0000  190.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  89.0000  84.0000  190.0000  4.0000  BW
    END-POINT  89.0000  84.0000  190.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
VALVE
    END-POINT  89.0000  84.0000  190.0000  4.0000  BW
    END-POINT  89.0000  94.0000  190.0000  4.0000  BW
    CENTRE-POINT  89.0000  89.0000  190.0000
    SKEY  VGBW
    ITEM-CODE  VLV4
    CATEGORY  ERECTION
WELD
    END-POINT  89.0000  94.0000  190.0000  4.0000  BW
    END-POINT  89.0000  94.0000  190.0000  4.0000  BW
    SKEY  WS
    CATEGORY  ERECTION
PIPE
    END-POINT  89.0000  94.0000  190.0000  4.0000  BW
    END-POINT  89.0000  164.0000  190.0000  4.0000  BW
    ITEM-CODE  P4
    CATEGORY  FABRICATION
WELD
    END-POINT  89.0000  164.0000  190.0000  4.0000  BW
    END-POINT  89.0000  164.0000  190.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
FLANGE
    END-POINT  89.0000  164.0000  190.0000  4.0000  BW
    END-POINT  89.0000  167.0000  190.0000  4.0000  FL
    SKEY  FLWN
    ITEM-CODE  FLG4
    CATEGORY  FABRICATION
MATERIALS
ITEM-CODE  FLG4
    DESCRIPTION  4 in WN Flange 150# A105
ITEM-CODE  P4
    DESCRIPTION  4 in Pipe STD A106B
ITEM-CODE  ELB4
    DESCRIPTION  4 in 90 Elbow LR BW
ITEM-CODE  TEE4
    DESCRIPTION  4 in Equal Tee BW STD
ITEM-CODE  VLV4
    DESCRIPTION  4 in Gate Valve BW 150#
"""


def _extract_pdf_text(pdf_path: Path) -> str:
    """Best-effort PDF text extraction using PyMuPDF if available."""
    try:
        import fitz  # type: ignore
    except ImportError:
        return ""
    with fitz.open(pdf_path) as doc:
        return "\n".join(page.get_text("text") for page in doc)


def test_v7_defaults_unchanged_and_font_hook_not_called(tmp_path: Path, monkeypatch) -> None:
    opts = RenderOptions()
    assert opts.font_style == "helvetica"

    monkeypatch.setattr(
        render,
        "configure_pdf_font_style",
        lambda *a, **kw: pytest.fail("configure_pdf_font_style ran under default helvetica"),
    )

    doc = parse_document(_MULTI_RUN_SPOOL_PCF)
    res = render_pdf(doc, tmp_path / "default_v7.pdf", opts)
    assert len(res.welds) == 8


def test_v7_cli_font_style_flag_registration() -> None:
    parser = argparse.ArgumentParser(prog="render_iso.py")
    _common.add_render_style_flags(parser)
    help_text = parser.format_help()
    assert "--sim-font-style" in help_text

    for style in ("helvetica", "shx_cad", "hand_draft", "condensed"):
        parsed = parser.parse_args(["--sim-font-style", style])
        overrides = _common.render_style_overrides(parsed)
        assert overrides["font_style"] == style


@pytest.mark.parametrize("font_style", ["helvetica", "shx_cad", "hand_draft", "condensed"])
def test_v7_font_styles_render_cleanly_and_preserve_welds(tmp_path: Path, font_style: str) -> None:
    doc = parse_document(_MULTI_RUN_SPOOL_PCF)
    base_res = render_pdf(doc, tmp_path / "base.pdf", RenderOptions(drawing_no="FONT-TEST"))
    out_pdf = tmp_path / f"font_{font_style}.pdf"
    res = render_pdf(
        doc,
        out_pdf,
        RenderOptions(
            drawing_no="FONT-TEST",
            sheet_theme="isogen",
            font_style=font_style,
            add_pipe_supports=True,
            add_flow_arrows=True,
            add_offset_triangles=True,
        ),
    )
    assert out_pdf.is_file() and out_pdf.stat().st_size > 1500
    assert len(res.welds) == len(base_res.welds) == 8
    assert [(w.label, w.joint) for w in res.welds] == [(w.label, w.joint) for w in base_res.welds]


def test_v7_font_style_graceful_fallback_when_ttfs_missing(tmp_path: Path, monkeypatch) -> None:
    # Simulate Linux CI / environment with zero TTF files available
    monkeypatch.setattr(themes, "_default_font_dirs", lambda: ())

    doc = parse_document(_MULTI_RUN_SPOOL_PCF)
    expected_fallback = {
        "shx_cad": "Courier",
        "condensed": "Helvetica",
        "hand_draft": "Courier",
    }
    for style, expected_family in expected_fallback.items():
        pdf = fpdf.FPDF()
        pdf.add_page()
        info = themes.configure_pdf_font_style(pdf, style, font_dirs=())
        assert info["used_ttf"] is False
        assert info["family"] == expected_family
        # Exercise special characters (degree, em-dash, quotes) under fallback
        pdf.set_font("Helvetica", style="B", size=8.0)
        pdf.text(10, 10, '45\u00b0 1/8" \u2014 TEST FALLBACK')
        assert len(bytes(pdf.output())) > 400

        # Full render_pdf must succeed cleanly with zero crashes
        out_pdf = tmp_path / f"fallback_{style}.pdf"
        res = render_pdf(
            doc,
            out_pdf,
            RenderOptions(
                drawing_no=f"FB-{style}",
                sheet_theme="refinery_ta",
                font_style=style,
                add_offset_triangles=True,
                add_pipe_supports=True,
            ),
        )
        assert out_pdf.is_file() and out_pdf.stat().st_size > 1000
        assert len(res.welds) == 8

    with pytest.raises(ValueError, match="font style"):
        render_pdf(doc, tmp_path / "bad_font.pdf", RenderOptions(font_style="comic_sans"))


def test_v7_pipe_supports_all_five_styles_zero_phantom_welds(tmp_path: Path, monkeypatch) -> None:
    doc = parse_document(_MULTI_RUN_SPOOL_PCF)
    base_res = render_pdf(doc, tmp_path / "base_sup.pdf", RenderOptions(drawing_no="SUP-BASE"))

    seen_styles: set[str] = set()
    real_draw = themes.draw_pipe_support_symbols

    def _spy_supports(*args, **kwargs):
        styles = real_draw(*args, **kwargs)
        seen_styles.update(styles)
        return styles

    monkeypatch.setattr(render, "draw_pipe_support_symbols", _spy_supports)

    all_text: list[str] = []
    for i in range(8):
        out_pdf = tmp_path / f"sup_{i}.pdf"
        res = render_pdf(
            doc,
            out_pdf,
            RenderOptions(
                drawing_no=f"SUP-SEED-{i}",
                sheet_theme="isogen" if i % 2 == 0 else "refinery_ta",
                add_pipe_supports=True,
            ),
        )
        assert out_pdf.is_file() and out_pdf.stat().st_size > 1000
        # ZERO phantom welds ever added by any of the 5 pipe-support styles
        assert len(res.welds) == len(base_res.welds) == 8
        all_text.append(_extract_pdf_text(out_pdf))

    assert seen_styles == set(themes.PIPE_SUPPORT_STYLES)
    combined = "\n".join(all_text).upper()
    if combined.strip():
        assert "PIPE SHOE" in combined
        assert "U-BOLT GUIDE" in combined
        assert ("TRUNNION SUPPORT" in combined) or ("DUMMY LEG" in combined)
        assert "HANGER" in combined
        assert ("SST-" in combined) or ("5UBG" in combined) or ("55BAS" in combined)


def test_v7_flow_arrows_all_five_styles_zero_phantom_welds(tmp_path: Path, monkeypatch) -> None:
    doc = parse_document(_MULTI_RUN_SPOOL_PCF)
    base_res = render_pdf(doc, tmp_path / "base_arr.pdf", RenderOptions(drawing_no="ARR-BASE"))

    seen_styles: set[str] = set()
    real_draw = themes.draw_flow_arrows

    def _spy_arrows(*args, **kwargs):
        styles = real_draw(*args, **kwargs)
        seen_styles.update(styles)
        return styles

    monkeypatch.setattr(render, "draw_flow_arrows", _spy_arrows)

    for i in range(10):
        out_pdf = tmp_path / f"arr_{i}.pdf"
        res = render_pdf(
            doc,
            out_pdf,
            RenderOptions(
                drawing_no=f"ARR-SEED-{i}",
                sheet_theme="isogen",
                add_flow_arrows=True,
                add_insulation=(i % 2 == 0),
            ),
        )
        assert out_pdf.is_file() and out_pdf.stat().st_size > 1000
        # ZERO phantom welds ever added by any of the 5 flow arrow styles
        assert len(res.welds) == len(base_res.welds) == 8

    assert seen_styles == set(themes.FLOW_ARROW_STYLES)


def test_v7_split_shop_field_bom_preserves_all_rows() -> None:
    sample_rows = [{"item": str(i), "description": f"ITEM-{i}", "class": "FITTING"} for i in range(1, 7)]
    mode_counts = {"split": 0, "field_only": 0, "shop_only": 0}
    for s in range(200):
        rng = themes._rng_for(f"split-dist-{s}")
        shop, field, mode = themes._split_shop_field_bom_rows(sample_rows, rng)
        mode_counts[mode] += 1
        # Exact partition: every original row appears once, ZERO rows dropped
        combined_items = sorted(r["item"] for r in shop + field)
        assert combined_items == [str(i) for i in range(1, 7)]
        if mode == "split":
            assert len(shop) >= 1 and len(field) >= 1
        elif mode == "field_only":
            assert len(shop) == 0 and len(field) == 6
        else:
            assert len(shop) == 6 and len(field) == 0

    assert mode_counts["split"] > 70
    assert mode_counts["field_only"] > 10
    assert mode_counts["shop_only"] > 30

    # Small BOMs (< 3 rows) stay shop_only
    small = sample_rows[:2]
    shop, field, mode = themes._split_shop_field_bom_rows(small, themes._rng_for("tiny"))
    assert mode == "shop_only" and len(shop) == 2 and field == []


@pytest.mark.parametrize("theme", ["isogen", "refinery_ta"])
def test_v7_split_shop_field_bom_pdf_contains_every_bom_item(tmp_path: Path, theme: str) -> None:
    doc = parse_document(_MULTI_RUN_SPOOL_PCF)
    expected_tokens = [
        "4 IN WN FLANGE 150# A105",
        "4 IN PIPE STD A106B",
        "4 IN 90 ELBOW LR BW",
        "4 IN EQUAL TEE BW STD",
        "4 IN GATE VALVE BW 150#",
    ]
    saw_field_only = False
    saw_split = False

    for i in range(16):
        seed = f"BOM-SPLIT-{theme}-{i}"
        out_pdf = tmp_path / f"{theme}_{i}.pdf"
        res = render_pdf(
            doc,
            out_pdf,
            RenderOptions(
                drawing_no=seed,
                sheet_theme=theme,
            ),
        )
        assert out_pdf.is_file() and out_pdf.stat().st_size > 1500
        assert not res.bom_truncated
        assert len(res.bom) == 5

        rng_check = themes._rng_for(f"{seed}:{theme}:bom")
        _, _, mode = themes._split_shop_field_bom_rows(
            [{"item": b.item} for b in res.bom], rng_check
        )
        if mode == "field_only":
            saw_field_only = True
        elif mode == "split":
            saw_split = True

        pdf_text = _extract_pdf_text(out_pdf).upper()
        if pdf_text.strip():
            # Every single original BOM item MUST appear in the PDF text (ZERO dropped!)
            for tok in expected_tokens:
                assert tok in pdf_text, f"Missing BOM item {tok!r} in {theme} mode={mode}"
            assert ("FIELD MATERIAL" in pdf_text) or ("ERECTION ITEMS" in pdf_text) or ("FIELD ITEMS" in pdf_text)

    assert saw_split, f"Expected split Shop/Field BOM mode on {theme}"
    assert saw_field_only, f"Expected field-only BOM mode on {theme}"


def test_v7_cli_end_to_end_preserves_welds_csv(tmp_path: Path) -> None:
    pcf_path = tmp_path / "v7_spool.pcf"
    pcf_path.write_text(_MULTI_RUN_SPOOL_PCF, encoding="utf-8")

    base_dir = tmp_path / "base"
    proc_base = subprocess.run(
        [sys.executable, str(RENDER_ISO), str(pcf_path), "--out-dir", str(base_dir)],
        capture_output=True, text=True, check=False,
    )
    assert proc_base.returncode == 0, proc_base.stderr

    v7_dir = tmp_path / "v7"
    proc_v7 = subprocess.run(
        [
            sys.executable, str(RENDER_ISO), str(pcf_path),
            "--out-dir", str(v7_dir),
            "--sheet-theme", "isogen",
            "--sim-font-style", "condensed",
            "--sim-pipe-supports",
            "--sim-flow-arrows",
            "--sim-insulation",
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc_v7.returncode == 0, proc_v7.stderr
    assert (v7_dir / "v7_spool.pdf").is_file()

    with (base_dir / "v7_spool_welds.csv").open(newline="", encoding="utf-8") as fh:
        base_rows = list(csv.DictReader(fh))
    with (v7_dir / "v7_spool_welds.csv").open(newline="", encoding="utf-8") as fh:
        v7_rows = list(csv.DictReader(fh))

    assert len(v7_rows) == len(base_rows) == 8
    assert [r["label"] for r in v7_rows] == [r["label"] for r in base_rows]
    assert [r["joint"] for r in v7_rows] == [r["joint"] for r in base_rows]
