"""Client-invariance tests: default classic output, --sim-* isolation, and multi-exporter dialects."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import pytest

from pcf import (
    RenderOptions,
    derive_welds,
    parse_document,
    render,
    render_pdf,
    write_document,
)

fpdf = pytest.importorskip("fpdf")

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "scripts"
DEMO_PCF = REPO / "examples" / "simple_spool" / "demo_spool.pcf"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common  # noqa: E402


# ---------------------------------------------------------------------------
# Layer 1: Classic default production invariance & --sim-* flag namespace
# ---------------------------------------------------------------------------


def test_classic_default_render_invariance_and_zero_synthetic_leaks(tmp_path: Path, monkeypatch):
    """Default RenderOptions() must render classic production output with zero
    synthetic simulation overlays ever invoked."""
    opts = RenderOptions()
    assert opts.sheet_theme == "classic"
    assert opts.show_weld_summary is True
    assert opts.show_cut_table is True
    assert opts.blank_bom is False
    assert opts.add_flow_arrows is False
    assert opts.add_continuations is False
    assert opts.add_pipe_supports is False
    assert opts.add_insulation is False
    assert opts.add_clutter is False
    assert opts.add_distractors is False
    assert opts.add_redlines is False
    assert opts.show_iso_grid is False
    assert opts.hide_weld_symbols is False
    assert opts.spool_scale == 1.0
    assert opts.spool_offset_x == 0.0
    assert opts.spool_offset_y == 0.0

    # Trap every synthetic overlay helper to guarantee NONE execute by default.
    for fn_name in (
        "draw_flow_arrows",
        "draw_dashed_continuations",
        "draw_pipe_support_symbols",
        "draw_insulation_envelope",
        "draw_cad_clutter",
        "draw_hard_distractors",
        "draw_cad_redlines",
        "draw_stacked_dim_chains",
    ):
        monkeypatch.setattr(
            render,
            fn_name,
            lambda *a, _n=fn_name, **kw: pytest.fail(f"Synthetic helper {_n} ran under defaults"),
        )

    doc = parse_document(DEMO_PCF.read_text(encoding="utf-8"), source_path=str(DEMO_PCF))
    result, (pdf_p, welds_p, dims_p, bom_p, cuts_p) = _common.render_artifacts(
        doc, DEMO_PCF, {}, out_dir=tmp_path
    )

    for artifact in (pdf_p, welds_p, dims_p, bom_p, cuts_p):
        assert artifact.is_file() and artifact.stat().st_size > 0

    with welds_p.open(newline="", encoding="utf-8") as fh:
        weld_rows = list(csv.DictReader(fh))
    with bom_p.open(newline="", encoding="utf-8") as fh:
        bom_rows = list(csv.DictReader(fh))
    with cuts_p.open(newline="", encoding="utf-8") as fh:
        cut_rows = list(csv.DictReader(fh))

    assert len(result.welds) == len(weld_rows) == 5
    assert [r["label"] for r in weld_rows] == ["SW", "SW", "SW", "SW", "FW"]
    assert len(bom_rows) == 5
    assert not any(r["item"] == "?" for r in bom_rows)
    assert len(cut_rows) == 2


def test_sim_flag_namespace_and_legacy_aliases_parse_identically():
    """All 13 --sim-* flags live in the dedicated simulation help group, while
    legacy aliases remain accepted without cluttering --help."""
    parser = argparse.ArgumentParser(prog="render_iso.py")
    _common.add_render_style_flags(parser)

    help_text = parser.format_help()
    assert "Synthetic training / benchmark simulation (DO NOT use on production shop drawings)" in help_text
    for sim_flag in (
        "--sim-blank-bom",
        "--sim-flow-arrows",
        "--sim-continuations",
        "--sim-pipe-supports",
        "--sim-insulation",
        "--sim-clutter",
        "--sim-distractors",
        "--sim-redlines",
        "--sim-iso-grid",
        "--sim-hide-weld-symbols",
        "--sim-spool-scale",
        "--sim-spool-offset-x",
        "--sim-spool-offset-y",
    ):
        assert sim_flag in help_text

    # Suppressed legacy aliases stay out of --help...
    for legacy_flag in (
        "--blank-bom",
        "--add-flow-arrows",
        "--show-iso-grid",
        "--hide-weld-symbols",
        "--spool-scale",
    ):
        assert legacy_flag not in help_text

    # ...yet parse into identical render_style_overrides() dicts.
    new_args = parser.parse_args([
        "--sim-blank-bom", "--sim-flow-arrows", "--sim-continuations",
        "--sim-pipe-supports", "--sim-insulation", "--sim-clutter",
        "--sim-distractors", "--sim-redlines", "--sim-iso-grid",
        "--sim-hide-weld-symbols", "--sim-spool-scale", "0.8",
        "--sim-spool-offset-x", "-0.1", "--sim-spool-offset-y", "0.05",
    ])
    old_args = parser.parse_args([
        "--blank-bom", "--add-flow-arrows", "--add-continuations",
        "--add-pipe-supports", "--add-insulation", "--add-clutter",
        "--add-distractors", "--add-redlines", "--show-iso-grid",
        "--hide-weld-symbols", "--spool-scale", "0.8",
        "--spool-offset-x", "-0.1", "--spool-offset-y", "0.05",
    ])
    assert _common.render_style_overrides(new_args) == _common.render_style_overrides(old_args)
    assert _common.render_style_overrides(new_args)["show_iso_grid"] is True
    assert _common.render_style_overrides(new_args)["hide_weld_symbols"] is True
    assert _common.render_style_overrides(new_args)["blank_bom"] is True


# ---------------------------------------------------------------------------
# Layer 2: Multi-exporter dialect suite (ISOGEN, Plant 3D, SmartPlant, Revit)
# ---------------------------------------------------------------------------


_DIALECT_ISOGEN_V15 = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ISO-V15-001
    PIPING-SPEC  CS150
PIPE
    COMPONENT-IDENTIFIER  1
    END-POINT  0.0000  0.0000  0.0000  4.0000  BW
    END-POINT  60.0000  0.0000  0.0000  4.0000  BW
    MATERIAL-IDENTIFIER  1
    CATEGORY  FABRICATION
FLOW-ARROW
    CO-ORDS  30.0000  0.0000  0.0000  4.0000
    SKEY  FLOW
    FLOW  1
BEND
    COMPONENT-IDENTIFIER  2
    END-POINT  60.0000  0.0000  0.0000  4.0000  PL
    END-POINT  72.0000  12.0000  0.0000  4.0000  PL
    CENTRE-POINT  72.0000  0.0000  0.0000
    SKEY  PB
    ANGLE  9000
    BEND-RADIUS  3D
    MATERIAL-IDENTIFIER  1
    CATEGORY  FABRICATION
PIPE
    COMPONENT-IDENTIFIER  3
    END-POINT  72.0000  12.0000  0.0000  4.0000  BW
    END-POINT  72.0000  72.0000  0.0000  4.0000  BW
    MATERIAL-IDENTIFIER  1
    CATEGORY  FABRICATION
OLET
    COMPONENT-IDENTIFIER  4
    CENTRE-POINT  72.0000  42.0000  0.0000  4.0000
    BRANCH1-POINT  72.0000  42.0000  4.0000  1.0000  SW
    SKEY  SKSW
    MATERIAL-IDENTIFIER  2
WELD
    COMPONENT-IDENTIFIER  5
    MASTER-COMPONENT-IDENTIFIER  4
    END-POINT  72.0000  42.0000  0.0000  1.0000
    END-POINT  72.0000  42.0000  0.0000  1.0000
    SKEY  WW
    CATEGORY  FABRICATION
    LOCATION  CP
SAFETY-DISC
    COMPONENT-IDENTIFIER  6
    END-POINT  72.0000  72.0000  0.0000  4.0000  FL
    END-POINT  74.0000  72.0000  0.0000  4.0000  FL
    CENTRE-POINT  73.0000  72.0000  0.0000
    SKEY  RD
    FLOW  1
    MATERIAL-IDENTIFIER  3
PIPE
    END-POINT  74.0000  72.0000  0.0000  4.0000  FL
    END-POINT  74.0000  100.0000  0.0000  4.0000  BW
    MATERIAL-IDENTIFIER  1
    MATERIAL-LIST  EXCLUDE
INSULATION-SYMBOL
    CO-ORDS  15.0000  0.0000  0.0000  4.0000
    SKEY  INPP
MATERIALS
MATERIAL-IDENTIFIER  1
    ITEM-CODE  P-400
    DESCRIPTION  4 in Pipe A106B STD
MATERIAL-IDENTIFIER  2
    ITEM-CODE  SOL-100
    DESCRIPTION  1 in Sockolet 3000#
MATERIAL-IDENTIFIER  3
    ITEM-CODE  RD-400
    DESCRIPTION  4 in Rupture Disc
"""

_DIALECT_PLANT3D = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE P3D-1001
    PIPING-SPEC  CS150
END-CONNECTION-PIPELINE
    CO-ORDS  0.0000  0.0000  0.0000
    PIPELINE-REFERENCE  P3D-1000
FLANGE
    END-POINT  0.0000  0.0000  0.0000  4.0000  FL
    END-POINT  3.0000  0.0000  0.0000  4.0000  BW
    SKEY  FLWN
    ITEM-CODE  FLG4
    CATEGORY  FABRICATION
WELD
    END-POINT  3.0000  0.0000  0.0000  4.0000  BW
    END-POINT  3.0000  0.0000  0.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  3.0000  0.0000  0.0000  4.0000  BW
    END-POINT  63.0000  0.0000  0.0000  4.0000  BW
    ITEM-CODE  PIPE4
    CATEGORY  FABRICATION
TEE-SET-ON
    CENTRE-POINT  33.0000  0.0000  0.0000  4.0000
    BRANCH1-POINT  33.0000  0.0000  6.0000  2.0000  BW
    SKEY  TESO
    ITEM-CODE  STUB2
    CATEGORY  FABRICATION
WELD
    END-POINT  63.0000  0.0000  0.0000  4.0000  BW
    END-POINT  63.0000  0.0000  0.0000  4.0000  BW
    SKEY  WS
    CATEGORY  ERECTION
CAP
    END-POINT  66.0000  0.0000  0.0000  4.0000  BW
    END-POINT  63.0000  0.0000  0.0000  4.0000  BW
    SKEY  KABW
    ITEM-CODE  CAP4
    CATEGORY  FABRICATION
END-POSITION-CLOSED
    CO-ORDS  66.0000  0.0000  0.0000
MATERIALS
ITEM-CODE  FLG4
    DESCRIPTION  4 in WN Flange 150#
ITEM-CODE  PIPE4
    DESCRIPTION  4 in Pipe STD
ITEM-CODE  STUB2
    DESCRIPTION  2 in Set-On Stub
ITEM-CODE  CAP4
    DESCRIPTION  4 in BW Cap
"""

_DIALECT_SMARTPLANT = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE MM
UNITS-CO-ORDS MM
UNITS-WEIGHT KGS
PIPELINE-REFERENCE S3D-2001
    PIPING-SPEC  1C0031
PIPE
    COMPONENT-IDENTIFIER  10
    END-POINT  0.0  0.0  0.0  100.0  BW
    END-POINT  1500.0  0.0  0.0  100.0  BW
    ITEM-CODE  SP-P100
    CATEGORY  FABRICATION
FLOW-ARROW
    CO-ORDS  750.0  0.0  0.0  100.0
    SKEY  FLOW
    FLOW  3
SUPPORT
    COMPONENT-IDENTIFIER  11
    CO-ORDS  500.0  0.0  0.0  100.0
    SKEY  01HG
    ITEM-CODE  SUP-1
    CATEGORY  ERECTION
TML
    CO-ORDS  1000.0  0.0  0.0
    TAG  TML-01
    ENCLOSURE  ROUND
WELD
    COMPONENT-IDENTIFIER  12
    END-POINT  1500.0  0.0  0.0  100.0  BW
    END-POINT  1500.0  0.0  0.0  100.0  BW
    SKEY  WMF
    ANGLE  1500
    CATEGORY  ERECTION
VALVE
    COMPONENT-IDENTIFIER  13
    END-POINT  1500.0  0.0  0.0  100.0  BW
    END-POINT  1800.0  0.0  0.0  100.0  BW
    CENTRE-POINT  1650.0  0.0  0.0
    SKEY  CKBW
    FLOW  1
    ITEM-CODE  CKV-100
    CATEGORY  ERECTION
MATERIALS
ITEM-CODE  SP-P100
    DESCRIPTION  DN100 CS Pipe
ITEM-CODE  SUP-1
    DESCRIPTION  Pipe Hanger DN100
ITEM-CODE  CKV-100
    DESCRIPTION  DN100 Swing Check Valve
"""

_DIALECT_REVIT_CADMEP = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE REVIT-01
    PIPING-SPEC  ASTM A-53
COUPLING
    END-POINT  0.0000  0.0000  0.0000  6.0000  PL
    END-POINT  3.5000  0.0000  0.0000  6.0000  PL
    SKEY  COCP
    ITEM-CODE  1
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    FABRICATION-ITEM
COUPLING
    END-POINT  3.5000  0.0000  0.0000  6.0000  PL
    END-POINT  3.5625  0.0000  0.0000  6.0000  PL
    SKEY  COCP
    ITEM-CODE  2
    ITEM-DESCRIPTION  Shop Weld - .0625
    FABRICATION-ITEM
PIPE
    END-POINT  3.5625  0.0000  0.0000  6.0000  PL
    END-POINT  123.5625  0.0000  0.0000  6.0000  PL
    ITEM-CODE  3
    ITEM-DESCRIPTION  6 in Pipe Sch 40
    FABRICATION-ITEM
MISC-COMPONENT
    END-POINT  60.0000  0.0000  0.0000  6.0000  PL
    END-POINT  60.0000  0.0000  0.0000  6.0000  PL
    CENTRE-POINT  60.0000  0.0000  0.0000
    SKEY  CHPL
    ITEM-CODE  10
    ITEM-DESCRIPTION  6 inch pipe flow arrow
    FABRICATION-ITEM
WELDOLET
    CENTRE-POINT  90.0000  0.0000  0.0000  6.0000
    BRANCH1-POINT  90.0000  0.0000  4.0000  2.0000  BW
    SKEY  WTBW
    ITEM-CODE  4
    ITEM-DESCRIPTION  2 in Weldolet Sch 40
    FABRICATION-ITEM
COUPLING
    END-POINT  123.5625  0.0000  0.0000  6.0000  PL
    END-POINT  123.6250  0.0000  0.0000  6.0000  PL
    SKEY  COCP
    ITEM-CODE  5
    ITEM-DESCRIPTION  Field Weld - .0625
    FABRICATION-ITEM
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Weld Neck Flange RF STD #150
ITEM-CODE  2
    DESCRIPTION  Shop Weld - .0625
ITEM-CODE  3
    DESCRIPTION  6 in Pipe Sch 40
ITEM-CODE  4
    DESCRIPTION  2 in Weldolet Sch 40
ITEM-CODE  5
    DESCRIPTION  Field Weld - .0625
ITEM-CODE  10
    DESCRIPTION  6 inch pipe flow arrow
"""


@pytest.mark.parametrize(
    "name,text,expected_welds,expected_bom_items,expected_flow_arrows",
    [
        ("isogen_v15", _DIALECT_ISOGEN_V15, 1, {"P-400", "SOL-100", "RD-400"}, 2),
        ("plant3d", _DIALECT_PLANT3D, 3, {"FLG4", "PIPE4", "STUB2", "CAP4"}, 0),
        ("smartplant", _DIALECT_SMARTPLANT, 1, {"SP-P100", "SUP-1", "CKV-100"}, 2),
        ("revit_cadmep", _DIALECT_REVIT_CADMEP, 3, {"1", "3", "4"}, 0),
    ],
)
def test_multi_exporter_dialect_roundtrip_welds_and_bom(
    tmp_path: Path,
    name: str,
    text: str,
    expected_welds: int,
    expected_bom_items: set[str],
    expected_flow_arrows: int,
):
    """Every major CAD exporter dialect must round-trip losslessly, derive
    exact weld counts, keep bogus marks out of BOM, and render cleanly."""
    doc1 = parse_document(text)
    emitted = write_document(doc1)
    assert emitted == text
    doc2 = parse_document(emitted)
    assert write_document(doc2) == text

    welds = derive_welds(doc2)
    assert len(welds) == expected_welds

    pdf_out = tmp_path / f"{name}.pdf"
    res = render_pdf(doc2, pdf_out, RenderOptions())
    assert pdf_out.is_file() and pdf_out.stat().st_size > 1000
    assert len(res.welds) == expected_welds
    assert {r.item for r in res.bom} == expected_bom_items
    assert not any(r.item == "?" for r in res.bom)
    assert len(res.flow_arrows) == expected_flow_arrows
