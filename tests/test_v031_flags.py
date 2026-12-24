"""Tests for pcf2isometric v0.3.1 flags:
--ffw-as-shop, --ffw-allow, --sw-pullback, --jacket, --rev-desc/--date/--rev-row,
--show-iso-grid, and --hide-weld-symbols.
"""
from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import pytest

from pcf import (
    RenderOptions,
    build_cutlist,
    derive_welds,
    infer_dimensions,
    jacket_olet_dimensions,
    load_jacket_document,
    parse_document,
    render_pdf,
)

RENDER_ISO = Path(__file__).resolve().parents[1] / "scripts" / "render_iso.py"

_FFW_AND_SW_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE TEST-FFW-SW-01
PIPE
    END-POINT 0.000 0.000 0.000 2.000 SW
    END-POINT 36.000 0.000 0.000 2.000 BW
    ITEM-CODE PIPE2
    ITEM-DESCRIPTION Pipe 2" SCH 80
WELD
    END-POINT 0.000 0.000 0.000 2.000 SW
    END-POINT 0.000 0.000 0.000 2.000 SW
    SKEY WS
    ITEM-DESCRIPTION Field Socket Weld
WELD
    END-POINT 36.000 0.000 0.000 2.000 BW
    END-POINT 36.000 0.000 0.000 2.000 BW
    SKEY WF
    ITEM-DESCRIPTION Field Fit Weld
ELBOW
    END-POINT 36.000 0.000 0.000 2.000 BW
    END-POINT 39.000 0.000 3.000 2.000 BW
    CENTRE-POINT 39.000 0.000 0.000
    SKEY ELBW
    ITEM-CODE EL2
    ITEM-DESCRIPTION 90 Elbow BW
PIPE
    END-POINT 39.000 0.000 3.000 2.000 BW
    END-POINT 39.000 0.000 27.000 2.000 SW
    ITEM-CODE PIPE2
    ITEM-DESCRIPTION Pipe 2" SCH 80
ELBOW
    END-POINT 39.000 0.000 27.000 2.000 SW
    END-POINT 41.000 0.000 29.000 2.000 SW
    CENTRE-POINT 39.000 0.000 29.000
    SKEY ELSW
    ITEM-CODE ELSW2
    ITEM-DESCRIPTION 90 Elbow SW
MATERIALS
ITEM-CODE PIPE2
    DESCRIPTION Pipe 2" SCH 80
ITEM-CODE EL2
    DESCRIPTION 90 Elbow BW
ITEM-CODE ELSW2
    DESCRIPTION 90 Elbow SW
"""

_CORE_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
PIPELINE-REFERENCE CORE-LINE-01
FLANGE
    END-POINT 0.000 0.000 0.000 3.000 FL
    END-POINT 3.000 0.000 0.000 3.000 BW
    SKEY FLWN
    ITEM-CODE FLG3
    ITEM-DESCRIPTION 3" WN Flange 150#
WELD
    END-POINT 3.000 0.000 0.000 3.000 BW
    END-POINT 3.000 0.000 0.000 3.000 BW
    SKEY WW
PIPE
    END-POINT 3.000 0.000 0.000 3.000 BW
    END-POINT 63.000 0.000 0.000 3.000 BW
    ITEM-CODE P3
    ITEM-DESCRIPTION 3" Core Pipe SCH 40
WELD
    END-POINT 63.000 0.000 0.000 3.000 BW
    END-POINT 63.000 0.000 0.000 3.000 BW
    SKEY WF
FLANGE
    END-POINT 63.000 0.000 0.000 3.000 BW
    END-POINT 66.000 0.000 0.000 3.000 FL
    SKEY FLWN
    ITEM-CODE FLG3
    ITEM-DESCRIPTION 3" WN Flange 150#
MATERIALS
ITEM-CODE FLG3
    DESCRIPTION 3" WN Flange 150#
ITEM-CODE P3
    DESCRIPTION 3" Core Pipe SCH 40
"""

_JACKET_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
PIPELINE-REFERENCE CORE-LINE-01-JACKET
CAP
    END-POINT 8.000 0.000 0.000 6.000 BW
    END-POINT 11.000 0.000 0.000 6.000 BW
    SKEY KABW
    ITEM-CODE JCAP6
    ITEM-DESCRIPTION 6"x3" Jacket Cap
PIPE
    END-POINT 11.000 0.000 0.000 6.000 BW
    END-POINT 55.000 0.000 0.000 6.000 BW
    ITEM-CODE JP6
    ITEM-DESCRIPTION 6" Jacket Pipe SCH 40
OLET
    CENTRE-POINT 18.000 0.000 0.000 6.000
    BRANCH1-POINT 18.000 0.000 -4.000 1.000 SW
    SKEY SOSW
    ITEM-CODE JOL1
    ITEM-DESCRIPTION 1" Sockolet 3000#
OLET
    CENTRE-POINT 48.000 0.000 0.000 6.000
    BRANCH1-POINT 48.000 0.000 4.000 1.000 SW
    SKEY SOSW
    ITEM-CODE JOL1
    ITEM-DESCRIPTION 1" Sockolet 3000#
CAP
    END-POINT 55.000 0.000 0.000 6.000 BW
    END-POINT 58.000 0.000 0.000 6.000 BW
    SKEY KABW
    ITEM-CODE JCAP6
    ITEM-DESCRIPTION 6"x3" Jacket Cap
PIPELINE-REFERENCE CORE-LINE-01-CORE-REF
PIPE
    END-POINT 3.000 0.000 0.000 3.000 BW
    END-POINT 63.000 0.000 0.000 3.000 BW
    ITEM-CODE P3DUP
    ITEM-DESCRIPTION Duplicate Core Copy Should Be Ignored
MATERIALS
ITEM-CODE JCAP6
    DESCRIPTION 6"x3" Jacket Cap
ITEM-CODE JP6
    DESCRIPTION 6" Jacket Pipe SCH 40
ITEM-CODE JOL1
    DESCRIPTION 1" Sockolet 3000#
"""


def test_ffw_as_shop_relabels_only_ffw_and_keeps_ffw_allow():
    doc = parse_document(_FFW_AND_SW_PCF)
    default_welds = derive_welds(doc)
    assert [w.label for w in default_welds] == ["FW", "FFW"]
    assert [w.is_field_fit for w in default_welds] == [False, True]

    relabelled = derive_welds(doc, ffw_as_shop=True)
    # FIELD stays FW; FIELD_FIT becomes SW; is_field_fit metadata remains True
    assert [w.label for w in relabelled] == ["FW", "SW"]
    assert [w.is_field_fit for w in relabelled] == [False, True]

    # Cut list still honors --ffw-allow 6 even when --ffw-as-shop is active,
    # and subtracts --sw-pullback 0.125 on socket ends that are not FFW.
    pieces = build_cutlist(doc, ffw_allow_in=6.0, sw_pullback_in=0.125)
    by_raw = {round(p.raw_length): p for p in pieces}
    # 36" pipe: end1 is SW (-0.125"), end2 is FFW (+6.0") -> 41.875"
    p36 = by_raw[36]
    assert p36.cut_length == pytest.approx(36.0 + 6.0 - 0.125)
    assert p36.end1_info.end_tag == "SW"
    assert p36.end2_info.end_tag == "FFW"
    # 24" pipe: end1 is BW (0), end2 is SW (-0.125") -> 23.875"
    p24 = by_raw[24]
    assert p24.cut_length == pytest.approx(24.0 - 0.125)
    assert p24.end2_info.end_tag == "SW"

    # Sheet 1 leg dimensions stay true model lengths (not inflated by +6")
    dims = infer_dimensions(doc)
    assert all("41" not in d.computed_text(doc.units_coords) for d in dims)


def test_jacket_pipeline_0_only_bom_order_and_olet_dims(tmp_path):
    core_p = tmp_path / "core.pcf"
    jacket_p = tmp_path / "jacket.pcf"
    core_p.write_text(_CORE_PCF, encoding="utf-8")
    jacket_p.write_text(_JACKET_PCF, encoding="utf-8")

    jdoc = load_jacket_document(jacket_p)
    assert len(jdoc.pipelines) == 1
    assert jdoc.pipelines[0].reference == "CORE-LINE-01-JACKET"

    jdims = jacket_olet_dimensions(jdoc)
    assert len(jdims) == 1
    assert jdims[0][2] == "2'-6\" OLET C-C"

    pdf_out = tmp_path / "jacketed.pdf"
    res = render_pdf(
        parse_document(_CORE_PCF),
        pdf_out,
        RenderOptions(
            jacket_path=str(jacket_p),
            ffw_as_shop=True,
            ffw_allow_in=6.0,
            rev_desc="DRAFT FOR REVIEW",
            date="2026-12-24",
            rev_rows=["0|DRAFT FOR REVIEW|LG|12/24/26"],
        ),
    )
    assert pdf_out.is_file() and pdf_out.stat().st_size > 1000
    # Duplicate core pipeline in jacket PCF must never enter BOM
    descs = [b.description for b in res.bom]
    assert not any("Duplicate Core Copy" in d for d in descs)
    # Jacket BOM rows must exist and come AFTER core BOM rows
    jacket_indices = [i for i, d in enumerate(descs) if "jacket" in d.lower() or "sockolet" in d.lower()]
    core_indices = [i for i, d in enumerate(descs) if "core pipe" in d.lower() or "wn flange" in d.lower()]
    assert jacket_indices and core_indices
    assert min(jacket_indices) > max(core_indices)
    # OLET C-C dimension added
    assert any(d.kind == "jacket" and "OLET C-C" in (d.text or "") for d in res.dimensions)
    # --ffw-as-shop turned WF weld into SW, while --ffw-allow 6 still added +6" to cut piece
    assert all(w.label == "SW" for w in res.welds)
    assert res.cut_pieces[0].cut_length == pytest.approx(66.0)


def test_benchmark_grid_and_hidden_weld_symbols_cli(tmp_path):
    pcf_p = tmp_path / "bench_spool.pcf"
    pcf_p.write_text(_FFW_AND_SW_PCF, encoding="utf-8")
    out_dir = tmp_path / "out"

    proc = subprocess.run(
        [
            sys.executable,
            str(RENDER_ISO),
            str(pcf_p),
            "--out-dir", str(out_dir),
            "--no-continuations",
            "--ffw-as-shop",
            "--ffw-allow", "6",
            "--sw-pullback", "0.125",
            "--rev-desc", "BENCHMARK TEST",
            "--date", "2026-12-24",
            "--show-iso-grid",
            "--hide-weld-symbols",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert (out_dir / "bench_spool.pdf").is_file()
    # Even with --hide-weld-symbols, _welds.csv MUST still record every exact weld coordinate
    with open(out_dir / "bench_spool_welds.csv", newline="", encoding="utf-8") as fh:
        wrows = list(csv.DictReader(fh))
    assert len(wrows) == 2
    assert [r["label"] for r in wrows] == ["FW", "SW"]

    with open(out_dir / "bench_spool_cuts.csv", newline="", encoding="utf-8") as fh:
        crows = list(csv.DictReader(fh))
    assert len(crows) == 2
    assert any(r["end2_tag"] == "FFW" and float(r["cut_length"]) == pytest.approx(41.875) for r in crows)


def test_bom_and_cut_list_adjustable_first_col_and_wrapped_second_col(tmp_path, monkeypatch):
    """Long PC / CUT identifiers widen col 1 without overlapping col 2, and col 2 wraps cleanly."""
    import fpdf

    long_pcf = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE LONG-CODE-TEST
PIPE
    END-POINT 0.0 0.0 0.0 3.0 BW
    END-POINT 60.0 0.0 0.0 3.0 BW
    ITEM-CODE JA02-27461-13'-3 5/8"
    ITEM-DESCRIPTION PIPE, STD, CS, ERW, ASTM A53-B - JACKETED CORE VERY LONG DESCRIPTION TEXT
    FABRICATION-ITEM
WELD
    END-POINT 60.0 0.0 0.0 3.0
    END-POINT 60.0 0.0 0.0 3.0
    SKEY WF
    ITEM-CODE W-FFW
FLANGE
    END-POINT 60.0 0.0 0.0 3.0 BW
    END-POINT 63.0 0.0 0.0 3.0 FL
    SKEY FLWN
    ITEM-CODE JA02-10214-LONG-FLG
    ITEM-DESCRIPTION FLANGE WN, 150 LB, RF, ASTM A105, ASME B16.5 LONG SPEC
    FABRICATION-ITEM
"""
    placed: list[tuple[float, float, str]] = []
    orig_text = fpdf.FPDF.text

    def spy_text(self, x, y, text="", *args, **kwargs):
        placed.append((float(x), float(y), str(text)))
        return orig_text(self, x, y, text, *args, **kwargs)

    monkeypatch.setattr(fpdf.FPDF, "text", spy_text)

    pdf_out = tmp_path / "long_codes.pdf"
    res = render_pdf(
        parse_document(long_pcf),
        pdf_out,
        RenderOptions(ffw_allow_in=6.0),
    )
    assert pdf_out.is_file()

    # Check BOM header x-positions: DESCRIPTION must start well past the long PC label
    pc_hdr = next(x for x, _y, t in placed if t == "PC")
    desc_hdr = next(x for x, _y, t in placed if t == "DESCRIPTION")
    assert desc_hdr - pc_hdr > 18.0

    # Check that long BOM description wrapped onto multiple lines at desc_hdr
    desc_lines = [t for x, _y, t in placed if abs(x - desc_hdr) < 0.2 and t != "DESCRIPTION"]
    assert len(desc_lines) >= 3  # both items wrapped onto >= 2 lines total

    # Check CUT LIST header x-positions: NPS must start well past the long CUT label
    cut_hdr = next(x for x, _y, t in placed if t == "CUT")
    cut_hdr_y = next(y for x, y, t in placed if t == "CUT")
    cut_nps_hdr = next(x for x, y, t in placed if t == "NPS" and abs(y - cut_hdr_y) < 0.5)
    assert cut_nps_hdr - cut_hdr > 18.0
    assert res.cut_pieces[0].cut_length == pytest.approx(66.0)
