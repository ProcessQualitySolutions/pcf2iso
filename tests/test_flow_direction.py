"""Tests for native PCF flow-direction support (V13/V15) and standards fixes."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from pcf import (
    RenderOptions,
    build_continuation_map,
    build_cutlist,
    derive_flow_arrows,
    derive_welds,
    infer_dimensions,
    parse_document,
    render,
    render_pdf,
    write_document,
)

fpdf = pytest.importorskip("fpdf")

HEADER = (
    "ISOGEN-FILES ISOGEN.FLS\n"
    "UNITS-BORE INCH\n"
    "UNITS-CO-ORDS INCH\n"
    "UNITS-WEIGHT LBS\n"
    "PIPELINE-REFERENCE FLOW-LINE-01\n"
    "    PIPING-SPEC  CS150\n"
)


def _pipe_with_flow_arrow(flow_value: str) -> str:
    return (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  120.0000  0.0000  0.0000  4.0000  BW\n"
        + "    ITEM-CODE  1\n"
        + "    ITEM-DESCRIPTION  4 in Pipe Sch 40\n"
        + "FLOW-ARROW\n"
        + "    CO-ORDS  60.0000  0.0000  0.0000  4.0000\n"
        + "    SKEY  FLOW\n"
        + f"    FLOW  {flow_value}\n"
        + "MATERIALS\n"
        + "ITEM-CODE  1\n"
        + "    DESCRIPTION  4 in Pipe Sch 40\n"
    )


def test_flow_arrow_roundtrip_and_zero_contamination():
    text = _pipe_with_flow_arrow("1")
    doc = parse_document(text)

    # Lossless round-trip preserved byte-for-byte.
    assert write_document(doc) == text

    # FLOW-ARROW is an information item, never a physical component.
    assert [c.type for c in doc.real_components()] == ["PIPE"]
    assert len(doc.all_components()) == 2

    # Zero bogus welds (even with proximity FFW detection enabled).
    assert derive_welds(doc) == []
    assert derive_welds(doc, detect_ffw=True) == []

    # Cut list has only the single 120" pipe; dimensions are NOT split at x=60.
    cuts = build_cutlist(doc)
    assert len(cuts) == 1
    assert cuts[0].cut_length == pytest.approx(120.0)

    dims = infer_dimensions(doc)
    assert len(dims) == 1
    assert {dims[0].p_from, dims[0].p_to} == {(0.0, 0.0, 0.0), (120.0, 0.0, 0.0)}

    # No bogus continuation created at the flow arrow.
    assert build_continuation_map([("SHT-1", doc)])["SHT-1"] == []


@pytest.mark.parametrize(
    "flow_val,expected_mode,expected_dir",
    [
        ("1", 1, (1.0, 0.0, 0.0)),
        ("2", 2, (-1.0, 0.0, 0.0)),
        ("3", 3, (1.0, 0.0, 0.0)),
    ],
)
def test_flow_arrow_modes_and_directions(flow_val, expected_mode, expected_dir):
    doc = parse_document(_pipe_with_flow_arrow(flow_val))
    arrows = derive_flow_arrows(doc)
    assert len(arrows) == 1
    fa = arrows[0]
    assert fa.source == "flow-arrow"
    assert fa.mode == expected_mode
    assert fa.point == pytest.approx((60.0, 0.0, 0.0))
    assert fa.direction == pytest.approx(expected_dir)
    assert fa.inline is True


def test_flow_arrow_orphan_on_split_sheet_is_skipped():
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  60.0000  0.0000  0.0000  4.0000  BW\n"
        + "    ITEM-CODE  1\n"
        + "FLOW-ARROW\n"
        + "    CO-ORDS  500.0000  0.0000  0.0000  4.0000\n"
        + "    SKEY  FLOW\n"
        + "    FLOW  1\n"
    )
    doc = parse_document(text)
    assert derive_flow_arrows(doc) == []


def test_flow_arrow_master_component_identifier_disambiguates():
    text = (
        HEADER
        + "PIPE\n"
        + "    COMPONENT-IDENTIFIER  10\n"
        + "    END-POINT  0.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  60.0000  0.0000  0.0000  4.0000  BW\n"
        + "    ITEM-CODE  1\n"
        + "PIPE\n"
        + "    COMPONENT-IDENTIFIER  20\n"
        + "    END-POINT  60.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  60.0000  60.0000  0.0000  4.0000  BW\n"
        + "    ITEM-CODE  1\n"
        + "FLOW-ARROW\n"
        + "    MASTER-COMPONENT-IDENTIFIER  20\n"
        + "    CO-ORDS  60.0000  0.0000  0.0000  4.0000\n"
        + "    SKEY  FLOW\n"
        + "    FLOW  1\n"
    )
    arrows = derive_flow_arrows(parse_document(text))
    assert len(arrows) == 1
    assert arrows[0].direction == pytest.approx((0.0, 1.0, 0.0))


def test_component_level_flow_on_check_valve_filter_and_angle_valve():
    text = (
        HEADER
        + "VALVE\n"
        + "    END-POINT  0.0000  0.0000  0.0000  4.0000  FL\n"
        + "    END-POINT  12.0000  0.0000  0.0000  4.0000  FL\n"
        + "    CENTRE-POINT  6.0000  0.0000  0.0000\n"
        + "    SKEY  CKFL\n"
        + "    FLOW  2\n"
        + "    SPINDLE-DIRECTION  UP\n"
        + "    ITEM-CODE  10\n"
        + "FILTER\n"
        + "    END-POINT  12.0000  0.0000  0.0000  4.0000  FL\n"
        + "    END-POINT  24.0000  0.0000  0.0000  4.0000  FL\n"
        + "    SKEY  FIFL\n"
        + "    FLOW  1\n"
        + "    ITEM-CODE  11\n"
        + "VALVE-ANGLE\n"
        + "    END-POINT  24.0000  0.0000  0.0000  4.0000  FL\n"
        + "    END-POINT  30.0000  0.0000  18.0000  4.0000  FL\n"
        + "    CENTRE-POINT  30.0000  0.0000  0.0000\n"
        + "    SKEY  AVFL\n"
        + "    FLOW  1\n"
        + "    ITEM-CODE  12\n"
    )
    doc = parse_document(text)
    arrows = derive_flow_arrows(doc)
    assert len(arrows) == 3

    ck, flt, ang = arrows
    assert (ck.source, ck.mode, ck.inline) == ("component-flow", 2, False)
    assert ck.direction == pytest.approx((-1.0, 0.0, 0.0))

    assert (flt.source, flt.mode, flt.inline) == ("component-flow", 1, False)
    assert flt.direction == pytest.approx((1.0, 0.0, 0.0))

    # Angle valve longer leg is CP (30,0,0) -> EP2 (30,0,18), so FLOW 1 points +Z.
    assert (ang.source, ang.mode, ang.inline) == ("component-flow", 1, False)
    assert ang.direction == pytest.approx((0.0, 0.0, 1.0))


def test_misc_component_flow_arrow_dialect_with_and_without_flow_attr():
    base = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0000  0.0000  0.0000  6.0000  PL\n"
        + "    END-POINT  100.0000  0.0000  0.0000  6.0000  PL\n"
        + "    ITEM-CODE  1\n"
        + "MISC-COMPONENT\n"
        + "    END-POINT  50.0000  0.0000  0.0000  6.0000  PL\n"
        + "    END-POINT  50.0000  0.0000  0.0000  6.0000  PL\n"
        + "    CENTRE-POINT  50.0000  0.0000  0.0000\n"
        + "    SKEY  CHPL\n"
        + "    ITEM-CODE  10\n"
        + "    ITEM-DESCRIPTION  6 inch pipe flow arrow\n"
    )
    # Without FLOW attribute: zero direction evidence -> no flow arrow, no BOM row.
    doc_no_flow = parse_document(base)
    assert derive_flow_arrows(doc_no_flow) == []

    # With explicit FLOW 2: resolves along host pipe reversed, still excluded from BOM.
    doc_with_flow = parse_document(base + "    FLOW  2\n")
    arrows = derive_flow_arrows(doc_with_flow)
    assert len(arrows) == 1
    assert arrows[0].direction == pytest.approx((-1.0, 0.0, 0.0))
    assert arrows[0].inline is True


def test_render_native_flow_arrows_geometry_and_zero_bom_or_weld_leak(tmp_path: Path, monkeypatch):
    polygons_by_mode: dict[str, list[list[tuple[float, float]]]] = {}
    orig_draw = render._draw_native_flow_arrows

    for mode in ("1", "2", "3"):
        doc = parse_document(_pipe_with_flow_arrow(mode))
        captured: list[list[tuple[float, float]]] = []

        def spy_draw(canvas, proj, flow_arrows, comps, _cap=captured):
            orig_poly = canvas.pdf.polygon

            def rec_poly(points, *args, **kwargs):
                _cap.append(list(points))
                return orig_poly(points, *args, **kwargs)

            canvas.pdf.polygon = rec_poly
            try:
                return orig_draw(canvas, proj, flow_arrows, comps)
            finally:
                canvas.pdf.polygon = orig_poly

        monkeypatch.setattr(render, "_draw_native_flow_arrows", spy_draw)
        out_pdf = tmp_path / f"flow_{mode}.pdf"
        res = render_pdf(doc, out_pdf, RenderOptions(show_dimensions=False))
        assert out_pdf.is_file() and out_pdf.stat().st_size > 1000
        assert len(res.welds) == 0
        assert [row.item for row in res.bom] == ["1"]
        assert len(res.flow_arrows) == 1
        assert res.flow_arrows[0].mode == int(mode)
        polygons_by_mode[mode] = captured

    # FLOW 1 & 2 each draw 1 arrowhead triangle pointing in opposite 2D directions;
    # FLOW 3 draws 2 opposing arrowhead triangles.
    assert len(polygons_by_mode["1"]) == 1
    assert len(polygons_by_mode["2"]) == 1
    assert len(polygons_by_mode["3"]) == 2

    def _tip_dir(tri):
        tip = tri[0]
        base_mid = ((tri[1][0] + tri[2][0]) / 2.0, (tri[1][1] + tri[2][1]) / 2.0)
        dx, dy = tip[0] - base_mid[0], tip[1] - base_mid[1]
        n = math.hypot(dx, dy)
        return (dx / n, dy / n)

    d1 = _tip_dir(polygons_by_mode["1"][0])
    d2 = _tip_dir(polygons_by_mode["2"][0])
    assert d1[0] * d2[0] + d1[1] * d2[1] == pytest.approx(-1.0, abs=1e-4)

    d3a = _tip_dir(polygons_by_mode["3"][0])
    d3b = _tip_dir(polygons_by_mode["3"][1])
    assert d3a[0] * d3b[0] + d3a[1] * d3b[1] == pytest.approx(-1.0, abs=1e-4)


def test_render_component_flow_and_synthetic_flag_non_interference(tmp_path: Path, monkeypatch):
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  60.0000  0.0000  0.0000  4.0000  BW\n"
        + "    ITEM-CODE  1\n"
        + "VALVE\n"
        + "    END-POINT  60.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  72.0000  0.0000  0.0000  4.0000  BW\n"
        + "    CENTRE-POINT  66.0000  0.0000  0.0000\n"
        + "    SKEY  CKBW\n"
        + "    FLOW  1\n"
        + "    ITEM-CODE  2\n"
        + "PIPE\n"
        + "    END-POINT  72.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  132.0000  0.0000  0.0000  4.0000  BW\n"
        + "    ITEM-CODE  1\n"
    )
    doc = parse_document(text)

    synthetic_called = []
    monkeypatch.setattr(render, "draw_flow_arrows", lambda *a, **kw: synthetic_called.append(True))

    res = render_pdf(
        doc,
        tmp_path / "check_valve_flow.pdf",
        RenderOptions(add_flow_arrows=True),
    )
    assert (tmp_path / "check_valve_flow.pdf").is_file()
    assert len(res.flow_arrows) == 1
    assert res.flow_arrows[0].source == "component-flow"
    # Synthetic training flow arrows must NOT run when native PCF flow is present.
    assert synthetic_called == []

    # Without native flow, add_flow_arrows=True still triggers synthetic arrows.
    doc_plain = parse_document(text.replace("    FLOW  1\n", ""))
    res_plain = render_pdf(
        doc_plain,
        tmp_path / "plain_synth.pdf",
        RenderOptions(add_flow_arrows=True),
    )
    assert res_plain.flow_arrows == []
    assert synthetic_called == [True]


def test_v15_standards_compliance_fixes(tmp_path: Path):
    # 1. V15 MATERIAL-IDENTIFIER + indented ITEM-CODE + DESCRIPTION
    # 2. MATERIAL-LIST EXCLUDE / NOT-ON-MATERIAL-LIST
    # 3. Other V15 information items (INSULATION-SYMBOL, FLOOR-SYMBOL, PIPE-BREAK, BYPASS-CLOSURE-POINT)
    # 4. OLET with explicit associated WELD at CENTRE-POINT (no duplicate weld!)
    # 5. Mitre weld SKEYs (WMF, WMS, WMO) + PF/CL/GL/FA connection types
    text = (
        HEADER
        + "PIPE\n"
        + "    COMPONENT-IDENTIFIER  1\n"
        + "    END-POINT  0.0000  0.0000  0.0000  4.0000  PF\n"
        + "    END-POINT  120.0000  0.0000  0.0000  4.0000  BW\n"
        + "    MATERIAL-IDENTIFIER  1\n"
        + "OLET\n"
        + "    COMPONENT-IDENTIFIER  2\n"
        + "    CENTRE-POINT  60.0000  0.0000  0.0000  4.0000\n"
        + "    BRANCH1-POINT  60.0000  0.0000  6.0000  1.0000  SW\n"
        + "    SKEY  SKSW\n"
        + "    MATERIAL-IDENTIFIER  2\n"
        + "WELD\n"
        + "    COMPONENT-IDENTIFIER  3\n"
        + "    MASTER-COMPONENT-IDENTIFIER  2\n"
        + "    END-POINT  60.0000  0.0000  0.0000  1.0000\n"
        + "    END-POINT  60.0000  0.0000  0.0000  1.0000\n"
        + "    SKEY  WW\n"
        + "    LOCATION  CP\n"
        + "WELD\n"
        + "    END-POINT  120.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  120.0000  0.0000  0.0000  4.0000  BW\n"
        + "    SKEY  WMF\n"
        + "PIPE\n"
        + "    END-POINT  120.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  180.0000  0.0000  0.0000  4.0000  BW\n"
        + "    MATERIAL-IDENTIFIER  1\n"
        + "    MATERIAL-LIST  EXCLUDE\n"
        + "INSULATION-SYMBOL\n"
        + "    CO-ORDS  30.0000  0.0000  0.0000  4.0000\n"
        + "    SKEY  INPP\n"
        + "FLOOR-SYMBOL\n"
        + "    CO-ORDS  90.0000  0.0000  0.0000  4.0000\n"
        + "    SKEY  FLOR\n"
        + "BYPASS-CLOSURE-POINT\n"
        + "    CO-ORDS  100.0000  0.0000  0.0000\n"
        + "MATERIALS\n"
        + "MATERIAL-IDENTIFIER  1\n"
        + "    ITEM-CODE  P-400\n"
        + "    DESCRIPTION  4 in Seamless Pipe A106B\n"
        + "MATERIAL-IDENTIFIER  2\n"
        + "    ITEM-CODE  SOL-100\n"
        + "    DESCRIPTION  1 in Sockolet 3000#\n"
    )
    doc = parse_document(text)

    # PF connection type parsed cleanly.
    pipe0 = doc.real_components()[0]
    assert pipe0.end_points[0].connection_type == "PF"

    # Information items excluded from real_components.
    assert [c.type for c in doc.real_components()] == ["PIPE", "OLET", "WELD", "WELD", "PIPE"]

    # MATERIALS section resolves both MATERIAL-IDENTIFIER and ITEM-CODE.
    descs = doc.materials_descriptions()
    assert descs["1"] == "4 in Seamless Pipe A106B"
    assert descs["P-400"] == "4 in Seamless Pipe A106B"
    assert doc.materials_item_codes() == {"1": "P-400", "2": "SOL-100"}

    # Explicit weld at OLET CENTRE-POINT prevents duplicate set-on weld; WMF -> FFW.
    welds = derive_welds(doc)
    assert len(welds) == 2
    assert [(w.source, w.label) for w in welds] == [("explicit", "SW"), ("explicit", "FFW")]

    # BOM resolves MATERIAL-IDENTIFIER -> ITEM-CODE & DESCRIPTION and respects EXCLUDE.
    res = render_pdf(doc, tmp_path / "v15_compliance.pdf")
    bom_by_item = {row.item: row for row in res.bom}
    assert set(bom_by_item) == {"P-400", "SOL-100"}
    assert bom_by_item["P-400"].description == "4 in Seamless Pipe A106B"
    assert bom_by_item["P-400"].qty == 1  # second PIPE had MATERIAL-LIST EXCLUDE
    assert bom_by_item["SOL-100"].description == "1 in Sockolet 3000#"
