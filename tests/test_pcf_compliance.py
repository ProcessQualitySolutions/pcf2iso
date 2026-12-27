"""Regression suite locking down all 12 PCF V13/V15 standard compliance items (F1-F6, V1-V6).

Each test cites the governing Hexagon Smart Isogen PCF Reference Guide clause
so any future regression immediately points back to the specification.
"""

from __future__ import annotations

import inspect
import math
from pathlib import Path

import pytest

from pcf import (
    RenderOptions,
    build_cutlist,
    classify,
    connection_from_skey,
    derive_flow_arrows,
    derive_welds,
    infer_dimensions,
    is_pulled_bend,
    joint_from_skey,
    parse_document,
    pulled_bend_arc_length,
    render,
    render_pdf,
)

fpdf = pytest.importorskip("fpdf")

HEADER = (
    "ISOGEN-FILES ISOGEN.FLS\n"
    "UNITS-BORE INCH\n"
    "UNITS-CO-ORDS INCH\n"
    "UNITS-WEIGHT LBS\n"
    "PIPELINE-REFERENCE COMP-LINE-01\n"
    "    PIPING-SPEC  CS150\n"
)


# ---------------------------------------------------------------------------
# F1-F6: Initial Audit Compliance Fixes
# ---------------------------------------------------------------------------


def test_f1_v15_information_items_excluded_from_physical_bom_welds_and_dims(tmp_path: Path):
    """F1 — PCF V15 §15 (Reference Dimensions) & §17 (Other Information Items):
    FLOW-ARROW, INSULATION-SYMBOL, FLOOR-SYMBOL, WALL-SYMBOL, LOCATION-POINT,
    PIPE-BREAK, BIP-IDENTIFIER, INDUCTION-START/END, ISO-SPLIT-POINT,
    SPOOL-IDENTIFIER, SYSTEM-SPLIT, BYPASS-CLOSURE-POINT, REFERENCE-DIMENSION*,
    REFERENCED-ITEM, and JACKET-COMPONENTS are non-physical items and must not
    enter real_components(), BOM, welds, or split pipe dimensions.
    """
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0000  0.0000  0.0000  4.0000  BW\n"
        + "    END-POINT  120.0000  0.0000  0.0000  4.0000  BW\n"
        + "    ITEM-CODE  P4\n"
        + "FLOW-ARROW\n    CO-ORDS  20.0  0.0  0.0  4.0\n    SKEY  FLOW\n    FLOW  1\n"
        + "INSULATION-SYMBOL\n    CO-ORDS  30.0  0.0  0.0  4.0\n    SKEY  INPP\n"
        + "FLOOR-SYMBOL\n    CO-ORDS  40.0  0.0  0.0  4.0\n    SKEY  FLOR\n"
        + "WALL-SYMBOL\n    CO-ORDS  50.0  0.0  0.0  4.0\n    SKEY  WALL\n"
        + "LOCATION-POINT\n    CO-ORDS  60.0  0.0  0.0\n    SKEY  LOPT\n"
        + "PIPE-BREAK\n    CO-ORDS  70.0  0.0  0.0  4.0\n    SKEY  PBRK\n"
        + "BIP-IDENTIFIER\n    CO-ORDS  80.0  0.0  0.0\n    TEXT  Tie-in\n"
        + "INDUCTION-START\n    CO-ORDS  85.0  0.0  0.0\n    TEXT  IB1\n"
        + "INDUCTION-END\n    CO-ORDS  90.0  0.0  0.0\n"
        + "ISO-SPLIT-POINT\n    CO-ORDS  95.0  0.0  0.0\n"
        + "SPOOL-IDENTIFIER\n    CO-ORDS  100.0  0.0  0.0\n    TEXT  SP-1\n"
        + "SYSTEM-SPLIT\n    CO-ORDS  105.0  0.0  0.0\n"
        + "BYPASS-CLOSURE-POINT\n    CO-ORDS  110.0  0.0  0.0\n"
        + "REFERENCE-DIMENSION\n"
        + "REFERENCE-POINT-LOCATION\n    CO-ORDS  60.0  0.0  0.0\n"
        + "REFERENCE-DIMENSION-PRIME\n    CO-ORDS  60.0  24.0  0.0\n"
        + "REFERENCED-ITEM\n    CO-ORDS  60.0  24.0  0.0\n    SKEY  EQU4\n"
        + "MATERIALS\n"
        + "ITEM-CODE  P4\n"
        + "    DESCRIPTION  4 in Pipe Sch 40\n"
    )
    doc = parse_document(text)
    assert [c.type for c in doc.real_components()] == ["PIPE"]
    assert derive_welds(doc, detect_ffw=True) == []
    dims = infer_dimensions(doc)
    assert len(dims) == 1
    assert {dims[0].p_from, dims[0].p_to} == {(0.0, 0.0, 0.0), (120.0, 0.0, 0.0)}

    res = render_pdf(doc, tmp_path / "f1.pdf")
    assert [row.item for row in res.bom] == ["P4"]
    assert len(res.flow_arrows) == 1


def test_f2_v15_material_identifier_links_item_code_and_description(tmp_path: Path):
    """F2 — PCF V15 §9 (Materials) & §18 (Material Attributes):
    Recommended best practice links components via MATERIAL-IDENTIFIER n to a
    MATERIALS block containing MATERIAL-IDENTIFIER n, indented ITEM-CODE, and
    indented DESCRIPTION.
    """
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  6.0  BW\n"
        + "    END-POINT  60.0  0.0  0.0  6.0  BW\n"
        + "    MATERIAL-IDENTIFIER  1\n"
        + "ELBOW\n"
        + "    END-POINT  60.0  0.0  0.0  6.0  BW\n"
        + "    END-POINT  69.0  9.0  0.0  6.0  BW\n"
        + "    CENTRE-POINT  69.0  0.0  0.0\n"
        + "    SKEY  ELBW\n"
        + "    MATERIAL-IDENTIFIER  2\n"
        + "MATERIALS\n"
        + "MATERIAL-IDENTIFIER  1\n"
        + "    ITEM-CODE  PA6STD\n"
        + "    DESCRIPTION  6 in A106B STD Pipe\n"
        + "MATERIAL-IDENTIFIER  2\n"
        + "    ITEM-CODE  EL6LR90\n"
        + "    DESCRIPTION  6 in 90 LR Elbow A234 WPB\n"
    )
    doc = parse_document(text)
    descs = doc.materials_descriptions()
    assert descs["1"] == "6 in A106B STD Pipe"
    assert descs["PA6STD"] == "6 in A106B STD Pipe"
    assert doc.materials_item_codes() == {"1": "PA6STD", "2": "EL6LR90"}

    res = render_pdf(doc, tmp_path / "f2.pdf")
    by_item = {row.item: row for row in res.bom}
    assert set(by_item) == {"PA6STD", "EL6LR90"}
    assert by_item["EL6LR90"].description == "6 in 90 LR Elbow A234 WPB"
    assert "EL6LR90" in {c.item for c in res.callouts if c.kind == "material"}


def test_f3_material_list_exclude_and_not_on_material_list_suppress_bom(tmp_path: Path):
    """F3 — PCF V15 §11 (Allowable Attributes: MATERIAL-LIST) & V13 §08 pp.195-197:
    MATERIAL-LIST EXCLUDE, NOT-ON-MATERIAL-LIST, and BOLT-NOT-ON-MATERIAL-LIST
    must suppress components from the BOM.
    """
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  48.0  0.0  0.0  4.0  BW\n"
        + "    ITEM-CODE  KEEP-1\n"
        + "PIPE\n"
        + "    END-POINT  48.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  96.0  0.0  0.0  4.0  BW\n"
        + "    ITEM-CODE  DROP-1\n"
        + "    MATERIAL-LIST  EXCLUDE\n"
        + "FLANGE\n"
        + "    END-POINT  96.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  99.0  0.0  0.0  4.0  FL\n"
        + "    SKEY  FLWN\n"
        + "    ITEM-CODE  DROP-2\n"
        + "    NOT-ON-MATERIAL-LIST\n"
        + "BOLT\n"
        + "    CO-ORDS  99.0  0.0  0.0\n"
        + "    ITEM-CODE  DROP-3\n"
        + "    BOLT-NOT-ON-MATERIAL-LIST\n"
    )
    res = render_pdf(parse_document(text), tmp_path / "f3.pdf")
    assert [row.item for row in res.bom] == ["KEEP-1"]


def test_f4_endpoint_connection_types_include_pf_cl_gl_fa():
    """F4 — PCF V15 §10 (Coordinates) & §93 (Special Types of Joint):
    External keypoint connection type codes include PF (push fit), CL (clamped),
    GL (glued/fusion), and FA (flared/clamped).
    """
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  PF  FEMALE\n"
        + "    END-POINT  24.0  0.0  0.0  4.0  CL  MALE\n"
        + "    ITEM-CODE  1\n"
        + "PIPE\n"
        + "    END-POINT  24.0  0.0  0.0  4.0  GL\n"
        + "    END-POINT  48.0  0.0  0.0  4.0  FA\n"
        + "    ITEM-CODE  1\n"
    )
    pipes = parse_document(text).real_components()
    assert [p.connection_type for p in pipes[0].end_points] == ["PF", "CL"]
    assert [p.connection_type for p in pipes[1].end_points] == ["GL", "FA"]


def test_f5_explicit_weld_at_olet_centre_prevents_duplicate_set_on_weld():
    """F5 — PCF V13 §20 Welds (p.156) & Olets (pp.115-117):
    When an explicit WELD is already supplied at an OLET's CENTRE-POINT
    (LOCATION CP), Isogen must not imply a duplicate set-on weld there.
    """
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  60.0  0.0  0.0  4.0  BW\n"
        + "    ITEM-CODE  1\n"
        + "OLET\n"
        + "    COMPONENT-IDENTIFIER  2\n"
        + "    CENTRE-POINT  30.0  0.0  0.0  4.0\n"
        + "    BRANCH1-POINT  30.0  0.0  4.0  1.0  SW\n"
        + "    SKEY  SKSW\n"
        + "    ITEM-CODE  2\n"
        + "WELD\n"
        + "    COMPONENT-IDENTIFIER  3\n"
        + "    MASTER-COMPONENT-IDENTIFIER  2\n"
        + "    END-POINT  30.0  0.0  0.0  1.0\n"
        + "    END-POINT  30.0  0.0  0.0  1.0\n"
        + "    SKEY  WW\n"
        + "    LOCATION  CP\n"
    )
    welds = derive_welds(parse_document(text))
    assert len(welds) == 1
    assert (welds[0].source, welds[0].label) == ("explicit", "SW")


@pytest.mark.parametrize(
    "skey,extra,expected_label,expected_notes",
    [
        ("WM", "", "SW", ""),
        ("WMS", "", "FW", ""),
        ("WMF", "", "FFW", ""),
        ("WMO", "", "SW", "Offshore Weld"),
        ("WOFD", "", "FFW", "Offshore Weld"),
        ("WWJ", "", "SW", ""),
        ("ZZ", "    ERECTION-ITEM\n", "FW", ""),
        ("ZZ", "    OFFSHORE-ITEM\n", "SW", "Offshore Weld"),
    ],
)
def test_f6_v15_weld_skeys_and_erection_offshore_triggers(
    skey, extra, expected_label, expected_notes
):
    """F6 — PCF V15 §86 (WELD) & V13 §20 Welds (pp.164-168):
    Mitre/specialty weld SKEYs (WM/WMS/WMF/WMO/WOFD/WWJ) and bare
    ERECTION-ITEM / OFFSHORE-ITEM triggers classify accurately.
    """
    text = (
        HEADER
        + "WELD\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  BW\n"
        + f"    SKEY  {skey}\n"
        + extra
    )
    weld = derive_welds(parse_document(text))[0]
    assert (weld.label, weld.notes) == (expected_label, expected_notes)


# ---------------------------------------------------------------------------
# V1-V6: Follow-Up Compliance Fixes
# ---------------------------------------------------------------------------


def test_v1_pulled_bend_pb_is_pipe_length_not_elbow_or_welded_fitting(tmp_path: Path):
    """V1 — PCF V15 §20 (Pulled Bends) & §22 (BEND):
    A pulled bend (BEND with SKEY PB or PB+D) is formed from pipe:
    - No welds are shown/implied for the bend.
    - Bend does not appear separately as an ELBOW in the BOM.
    - Bend arc length is added to pipe length in BOM and cut list.
    - ELBOW and welded/fitting BEND (PBBW, BEBW) remain unaffected.
    """
    # 4" pipe (48") + 90-deg 3D pulled bend (R=12", arc=12*pi/2=18.8496") + 4" pipe (36")
    pulled_text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  PL\n"
        + "    END-POINT  48.0  0.0  0.0  4.0  PL\n"
        + "    ITEM-CODE  P4\n"
        + "    ITEM-DESCRIPTION  4 in Seamless Pipe\n"
        + "BEND\n"
        + "    END-POINT  48.0  0.0  0.0  4.0  PL\n"
        + "    END-POINT  60.0  12.0  0.0  4.0  PL\n"
        + "    CENTRE-POINT  60.0  0.0  0.0\n"
        + "    SKEY  PB\n"
        + "    ANGLE  9000\n"
        + "    BEND-RADIUS  3D\n"
        + "    ITEM-CODE  P4\n"
        + "    ITEM-DESCRIPTION  4 in Seamless Pipe\n"
        + "PIPE\n"
        + "    END-POINT  60.0  12.0  0.0  4.0  PL\n"
        + "    END-POINT  60.0  48.0  0.0  4.0  PL\n"
        + "    ITEM-CODE  P4\n"
        + "    ITEM-DESCRIPTION  4 in Seamless Pipe\n"
    )
    doc = parse_document(pulled_text)
    bend = next(c for c in doc.real_components() if c.type == "BEND")
    assert is_pulled_bend(bend.type, bend.skey)
    expected_arc = 12.0 * (math.pi / 2.0)
    assert pulled_bend_arc_length(bend, "INCH", "INCH") == pytest.approx(expected_arc, rel=1e-4)

    # Zero welds implied at pulled bend ends even with detect_ffw=True.
    assert derive_welds(doc, detect_ffw=True) == []

    # Cut list total equals straight pipes + bend arc length.
    cuts = build_cutlist(doc)
    assert sum(c.cut_length for c in cuts) == pytest.approx(48.0 + 36.0 + expected_arc, rel=1e-4)

    # BOM has ONLY the single PIPE row (no ELBOW row) with full pipe + bend length.
    res = render_pdf(doc, tmp_path / "pulled_bend.pdf")
    assert len(res.bom) == 1
    assert res.bom[0].cls == "PIPE"
    assert res.bom[0].item == "P4"
    assert res.bom[0].length_in == pytest.approx(48.0 + 36.0 + expected_arc, abs=0.01)
    assert not any(c.kind == "material" for c in res.callouts)

    # Welded/fitting BEND (SKEY PBBW) and ELBOW (SKEY ELBW) stay unaffected.
    assert not is_pulled_bend("BEND", "PBBW")
    assert not is_pulled_bend("BEND", "BEBW")
    assert not is_pulled_bend("ELBOW", "PB")

    fitting_text = pulled_text.replace("SKEY  PB", "SKEY  PBBW").replace(
        "    ITEM-CODE  P4\n    ITEM-DESCRIPTION  4 in Seamless Pipe\nPIPE",
        "    ITEM-CODE  FB4\n    ITEM-DESCRIPTION  4 in Welded Pipe Bend\nPIPE",
    )
    fit_doc = parse_document(fitting_text)
    # Welded fitting bend triggers proximity FFWs and appears as ELBOW in BOM.
    assert len(derive_welds(fit_doc, detect_ffw=True)) == 2
    fit_res = render_pdf(fit_doc, tmp_path / "fitting_bend.pdf")
    assert {r.cls for r in fit_res.bom} == {"PIPE", "ELBOW"}


def test_v2_connection_from_skey_restricts_so_to_flanges_only():
    """V2 — PCF V13 §20 Fabricated Tees (pp.140-143) & V15 §44 (FLANGE):
    SO means Slip-On only on flanges (FLSO/FOSO/JFSO -> FL). On tees
    (TESO/TSSO/TTSO/TOSO/TYSO), SO means welded Set-On and must NOT map to FL.
    """
    assert connection_from_skey("FLSO") == "FL"
    assert connection_from_skey("FOSO") == "FL"
    assert connection_from_skey("JFSO") == "FL"

    for tee_skey in ("TESO", "TSSO", "TTSO", "TOSO", "TYSO"):
        assert connection_from_skey(tee_skey) is None
        assert joint_from_skey(tee_skey) == "FW"

    assert connection_from_skey("ELPF") == "PF"
    assert connection_from_skey("ELCL") == "CL"
    assert connection_from_skey("ELGL") == "GL"
    assert connection_from_skey("ELFA") == "FA"


def test_v3_uncoded_components_omitted_from_bom(tmp_path: Path):
    """V3 — PCF V15 §9 (Materials) & V13 §08 p.195:
    Components without an ITEM-CODE (and without MATERIAL-IDENTIFIER) are
    excluded from the material list by default — no '?' BOM rows.
    """
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  48.0  0.0  0.0  4.0  BW\n"
        + "    ITEM-CODE  P4\n"
        + "    ITEM-DESCRIPTION  4 in Pipe\n"
        + "ELBOW\n"
        + "    END-POINT  48.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  54.0  6.0  0.0  4.0  BW\n"
        + "    CENTRE-POINT  54.0  0.0  0.0\n"
        + "    SKEY  ELBW\n"
        + "    ITEM-DESCRIPTION  Uncoded Elbow\n"
    )
    res = render_pdf(parse_document(text), tmp_path / "v3.pdf")
    assert [row.item for row in res.bom] == ["P4"]
    assert not any(row.item == "?" for row in res.bom)


def test_v4_cap_dome_orientation_invariant_under_endpoint_reversal(tmp_path: Path, monkeypatch):
    """V4 — PCF V15 §24 (CAP):
    CAP dome position and outward orientation must be determined from
    connectivity (welded end vs closed end), not hardcoded to END-POINT[0].
    Reversing the CAP's two END-POINT lines must draw the exact same dome.
    """
    def _cap_doc(reverse_cap_eps: bool) -> str:
        ep_a = "    END-POINT  48.0  0.0  0.0  4.0  BW\n"  # welded end
        ep_b = "    END-POINT  52.0  0.0  0.0  4.0  BW\n"  # closed end
        cap_eps = (ep_b + ep_a) if reverse_cap_eps else (ep_a + ep_b)
        return (
            HEADER
            + "PIPE\n"
            + "    END-POINT  0.0  0.0  0.0  4.0  BW\n"
            + "    END-POINT  48.0  0.0  0.0  4.0  BW\n"
            + "    ITEM-CODE  P4\n"
            + "CAP\n"
            + cap_eps
            + "    SKEY  KABW\n"
            + "    ITEM-CODE  C4\n"
        )

    recorded: list[tuple[tuple[float, float], tuple[float, float]]] = []
    orig_draw_cap = render._draw_cap

    def spy_cap(canvas, end, axis_into_pipe):
        recorded.append((end, axis_into_pipe))
        return orig_draw_cap(canvas, end, axis_into_pipe)

    monkeypatch.setattr(render, "_draw_cap", spy_cap)

    render_pdf(parse_document(_cap_doc(False)), tmp_path / "cap_fwd.pdf")
    render_pdf(parse_document(_cap_doc(True)), tmp_path / "cap_rev.pdf")

    assert len(recorded) == 2
    (end_fwd, axis_fwd), (end_rev, axis_rev) = recorded
    assert end_fwd == pytest.approx(end_rev, abs=1e-4)
    assert axis_fwd == pytest.approx(axis_rev, abs=1e-4)


def test_v5_safety_disc_classified_and_rendered_with_callout_anchor(tmp_path: Path, monkeypatch):
    """V5 — PCF V15 §53 (SAFETY-DISC):
    SAFETY-DISC (SKEY RD) is a distinct flow-bearing inline component (not a
    silent GASKET), renders with its own recognizable symbol, appears in BOM,
    receives a callout anchor, and supports FLOW 1|2|3.
    """
    assert classify("SAFETY-DISC") == "SAFETY_DISC"
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  FL\n"
        + "    END-POINT  36.0  0.0  0.0  4.0  FL\n"
        + "    ITEM-CODE  P4\n"
        + "SAFETY-DISC\n"
        + "    END-POINT  36.0  0.0  0.0  4.0  FL\n"
        + "    END-POINT  38.0  0.0  0.0  4.0  FL\n"
        + "    CENTRE-POINT  37.0  0.0  0.0\n"
        + "    SKEY  RD\n"
        + "    FLOW  1\n"
        + "    ITEM-CODE  RD4\n"
        + "    ITEM-DESCRIPTION  4 in Rupture Disc 150#\n"
        + "PIPE\n"
        + "    END-POINT  38.0  0.0  0.0  4.0  FL\n"
        + "    END-POINT  72.0  0.0  0.0  4.0  FL\n"
        + "    ITEM-CODE  P4\n"
    )
    doc = parse_document(text)
    arrows = derive_flow_arrows(doc)
    assert len(arrows) == 1
    assert arrows[0].component_type == "SAFETY-DISC"

    drawn = []
    orig_draw_rd = render._draw_safety_disc

    def spy_rd(*args, **kwargs):
        drawn.append(True)
        return orig_draw_rd(*args, **kwargs)

    monkeypatch.setattr(render, "_draw_safety_disc", spy_rd)
    res = render_pdf(doc, tmp_path / "safety_disc.pdf")
    assert drawn == [True]
    assert any(r.item == "RD4" and r.cls == "SAFETY_DISC" for r in res.bom)
    assert "RD4" in {c.item for c in res.callouts if c.kind == "material"}


def test_v6_no_dead_message_branch_in_draw_component():
    """V6 — PCF V15 §14 (Messages):
    Remove unreachable dead `elif cls == "MESSAGE":` branch from _draw_component
    while keeping standalone MESSAGE records out of real_components() and BOM.
    """
    src = inspect.getsource(render._draw_component)
    assert 'cls == "MESSAGE"' not in src
    text = (
        HEADER
        + "PIPE\n"
        + "    END-POINT  0.0  0.0  0.0  4.0  BW\n"
        + "    END-POINT  36.0  0.0  0.0  4.0  BW\n"
        + "    ITEM-CODE  P4\n"
        + "MESSAGE-SQUARE\n"
        + "    CO-ORDS  18.0  0.0  0.0\n"
        + "    TEXT  HOLD FOR INSPECTION\n"
    )
    doc = parse_document(text)
    assert [c.type for c in doc.real_components()] == ["PIPE"]
