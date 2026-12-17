"""Rendering, weld position capture, and dimension inference/override."""

import contextlib
import json

import pytest

from pcf import (
    RenderOptions,
    infer_dimensions,
    load_sidecar,
    merge_with_sidecar,
    render_pdf,
    sidecar_path,
    write_sidecar,
)

fpdf = pytest.importorskip("fpdf")


def test_sidecar_path_keeps_dotted_stems(tmp_path):
    # Line numbers and spool ids carry dots. Every sheet of a job must get its
    # own sidecar instead of all collapsing onto "12.dims.json".
    a = sidecar_path(tmp_path / "12.5878 - BREWSTER CHEESE_SHT_1.pdf")
    b = sidecar_path(tmp_path / "12.5878 - BREWSTER CHEESE_SHT_2.pdf")
    assert a.name == "12.5878 - BREWSTER CHEESE_SHT_1.dims.json"
    assert b.name == "12.5878 - BREWSTER CHEESE_SHT_2.dims.json"
    assert a != b
    assert sidecar_path(tmp_path / "plain.pdf").name == "plain.dims.json"
    # non-PDF inputs keep their full name and just gain the suffix
    assert sidecar_path(tmp_path / "12.5878.pcf").name == "12.5878.pcf.dims.json"


def test_render_produces_pdf_and_weld_positions(example_doc, tmp_path):
    out = tmp_path / "demo.pdf"
    result = render_pdf(example_doc, out, RenderOptions(project="P", job="J"))
    assert out.is_file() and out.stat().st_size > 1000
    # default sheet is tabloid (11x17), the industry standard for isos
    assert result.page_width_mm == 431.8
    assert result.page_height_mm == 279.4
    assert len(result.welds) == 5
    for weld in result.welds:
        assert 0 < weld.x_mm < result.page_width_mm
        assert 0 < weld.y_mm < result.page_height_mm
    assert not result.warnings


def test_weld_positions_deterministic(example_doc, tmp_path):
    first = render_pdf(example_doc, tmp_path / "a.pdf", RenderOptions())
    second = render_pdf(example_doc, tmp_path / "b.pdf", RenderOptions())
    assert [(w.number, w.x_mm, w.y_mm) for w in first.welds] == \
           [(w.number, w.x_mm, w.y_mm) for w in second.welds]


def test_balloon_spread_changes_spacing(example_doc, tmp_path):
    import math

    def mean_leader(result):
        # spread controls the leadered material (item-number) callouts
        leadered = [c for c in result.callouts if c.leadered]
        assert leadered
        return sum(
            math.hypot(c.x_mm - c.anchor_x_mm, c.y_mm - c.anchor_y_mm)
            for c in leadered
        ) / len(leadered)

    packed = render_pdf(example_doc, tmp_path / "packed.pdf",
                        RenderOptions(balloon_spread=0.5))
    normal = render_pdf(example_doc, tmp_path / "normal.pdf",
                        RenderOptions(balloon_spread=1.0))
    spread = render_pdf(example_doc, tmp_path / "spread.pdf",
                        RenderOptions(balloon_spread=2.0))
    assert mean_leader(packed) < mean_leader(normal) < mean_leader(spread)
    # the weld DOTS are fixed to geometry and never move with spread
    assert [(w.x_mm, w.y_mm) for w in packed.welds] == \
           [(w.x_mm, w.y_mm) for w in spread.welds]


def test_every_instance_of_a_bom_row_is_ballooned(tmp_path):
    """Six elbows off one BOM row need six item-number boxes, not one.

    A fitter identifies the fitting in front of them by its balloon. Drawing
    the row once, at whichever instance happened to come first, left every
    other identical fitting on the sheet unlabelled.
    """
    from pcf import parse_document

    doc = parse_document(_PIPELESS_SPOOL_PCF)   # two identical #9 flanges
    result = render_pdf(doc, tmp_path / "every.pdf", RenderOptions())
    items = [c.item for c in result.callouts if c.kind == "material"]
    assert items.count("9") == 2
    # ... and each balloon leads to its own component, not to a shared anchor.
    anchors = {(c.anchor_x_mm, c.anchor_y_mm)
               for c in result.callouts if c.kind == "material" and c.item == "9"}
    assert len(anchors) == 2

    # The old one-per-row behaviour stays reachable.
    once = render_pdf(doc, tmp_path / "once.pdf",
                      RenderOptions(balloon_every_instance=False))
    assert [c.item for c in once.callouts if c.kind == "material"].count("9") == 1


def test_cut_pieces_and_materials_share_one_callout_style(example_doc, tmp_path):
    """A cut label and an item number are the same kind of mark.

    Cut labels used to be written bare against the centreline with no leader,
    so which run one belonged to came down to proximity -- no answer at all
    once the sheet is busy or the not-to-scale warp brings two runs close.
    Both kinds now stand off the pipe in the same box and point at what they
    name.
    """
    import math

    result = render_pdf(example_doc, tmp_path / "callouts.pdf", RenderOptions())
    kinds = {c.kind for c in result.callouts}
    assert kinds == {"pipe", "material"}
    for callout in result.callouts:
        assert callout.leadered
        leader = math.hypot(callout.x_mm - callout.anchor_x_mm,
                            callout.y_mm - callout.anchor_y_mm)
        assert leader >= 5.0, callout        # never parked on the run itself


def test_label_placement_keeps_clear_of_drawn_geometry():
    """A spool label must not land on the pipeline it names.

    Placement used to score candidates against other *labels* only, so the
    first label on a sheet -- always a spool box, they are drawn first --
    took its opening candidate whatever geometry was underneath. The result
    was spool ids struck through by their own run.
    """
    from pcf.render import _Canvas, _seg_hits_box

    def place(avoid):
        canvas = _Canvas(None, bounds=(0.0, 0.0, 200.0, 200.0))
        # A long run straight through the middle of the sheet.
        canvas.segments.append(((20.0, 100.0), (180.0, 100.0)))
        anchor = (100.0, 100.0)          # on the run, as a spool anchor is
        # Drawing centre to the left, so "outward" points straight along the
        # run: pushing the label further out never gets it off the pipe.
        pos = canvas.place_label(anchor, 30.0, 5.0, (20.0, 100.0),
                                 min_leader=12.0, avoid_geometry=avoid)
        return (pos[0] - 15.0, pos[1] - 2.5, 30.0, 5.0)

    assert not _seg_hits_box((20.0, 100.0), (180.0, 100.0), place(True))
    # ... and the geometry-blind path is what put it there in the first place.
    assert _seg_hits_box((20.0, 100.0), (180.0, 100.0), place(False))


class _SymbolSpy:
    """Records what a weld symbol draws, without needing a real page."""

    def __init__(self):
        self.dots = []
        self.polylines = []
        self.lines = []

    def dot(self, centre, r=0.8):
        self.dots.append((centre, r))

    def polyline(self, pts, width=0.4, close=False, record=True):
        self.polylines.append(list(pts))

    def line(self, a, b, width=0.4, record=True):
        self.lines.append((a, b))


def test_socket_weld_is_a_bracket_and_butt_weld_is_a_dot():
    """A socket weld is not the same joint as a butt weld and must not read
    like one. The pipe/nipple/swage goes *into* a socket, so the symbol is a
    square bracket sitting at the joint and opening towards the inserted
    member -- which is why the weld carries `insert_toward`.
    """
    from pcf.render import Projector, RenderOptions, _draw_weld_symbol
    from pcf.welds import Weld

    proj = Projector(RenderOptions())

    def draw(joint, insert_toward):
        spy = _SymbolSpy()
        weld = Weld(number=1, label="SW", joint=joint, source="coupling",
                    x=0.0, y=0.0, z=0.0, bore=3.0, gap=None, pipeline="P",
                    description="Socket Weld", uci=None,
                    insert_toward=insert_toward)
        _draw_weld_symbol(spy, proj, weld, proj.page(weld.xyz))
        return spy

    butt = draw("BW", (10.0, 0.0, 0.0))
    assert butt.dots and not butt.polylines

    socket = draw("SW", (10.0, 0.0, 0.0))
    assert not socket.dots
    assert len(socket.polylines) == 1
    assert len(socket.polylines[0]) == 4      # arm, spine, spine, arm

    # The bracket opens towards the inserted member: both arm tips sit on the
    # same side as insert_toward, and flipping that flips the bracket.
    def arm_side(spy):
        pts = spy.polylines[0]
        target = proj.page((10.0, 0.0, 0.0))
        # arm tips are pts[0] and pts[3]; spine corners pts[1], pts[2]
        return ((pts[0][0] - pts[1][0]) * (target[0]) +
                (pts[0][1] - pts[1][1]) * (target[1]))

    other = draw("SW", (-10.0, 0.0, 0.0))
    assert arm_side(socket) * arm_side(other) < 0

    # No inserted member (fitting welded straight to fitting): plain dot.
    assert draw("SW", None).dots


def test_weld_coupling_never_stamps_a_symbol_over_its_dot(tmp_path):
    """The not-to-scale warp inflates a 1/16" shop-weld gap to millimetres.

    The suppression test used to measure the *projected* span, so a warped
    weld coupling sailed past the 3 mm threshold and stamped its body line
    and cross bar across the weld dot -- "a line on top of a weld dot". It is
    measured in the model now, where the gap is 1/16" whatever the warp does.
    """
    from pcf import parse_document
    from pcf.render import Projector, RenderOptions, _draw_component
    from pcf.skeys import classify

    doc = parse_document(_PIPELESS_SPOOL_PCF)
    proj = Projector(RenderOptions())
    proj.fit([p.xyz for c in doc.real_components() for p in c.all_points()],
             (0.0, 0.0, 200.0, 200.0))
    couplings = [c for c in doc.real_components()
                 if classify(c.type) == "COUPLING"
                 and "shop weld" in (c.description or "").lower()]
    assert couplings, "fixture should contain shop-weld couplings"
    for comp in couplings:
        spy = _SymbolSpy()
        # No anchor: a weld coupling is not a ballooned material item.
        assert _draw_component(spy, proj, comp, doc) is None
        # Exactly one stroke -- the bridge that keeps the run continuous
        # across the warped gap. A second one would be the coupling's cross
        # bar, i.e. the line stamped over the weld dot.
        assert len(spy.lines) == 1
        assert not spy.polylines and not spy.dots


def test_olet_is_a_boss_tangent_to_the_header():
    """An olet is a fitting welded onto the run, not a bare centreline.

    It used to draw as a stub line plus a 0.8 mm open circle at the root --
    and the weld pass stamps a 0.9 mm *filled* dot on that exact point, so
    the only olet marking on the sheet was completely buried and the branch
    read as a line leaving a dot.
    """
    import math

    from pcf.render import Projector, RenderOptions, _draw_olet

    proj = Projector(RenderOptions())
    centre = (0.0, 0.0)
    branch = (0.0, 40.0)          # branch heads straight down the page
    header = (10.0, 5.0)          # header runs down-right, as an iso run does

    spy = _SymbolSpy()
    face = _draw_olet(spy, proj, centre, branch, header)

    assert len(spy.polylines) == 1
    box = spy.polylines[0]
    assert len(box) == 4

    # Long edges are parallel to the header *as drawn*: the cross product of
    # the box edge with the header direction is zero.
    edge = (box[3][0] - box[0][0], box[3][1] - box[0][1])
    assert math.isclose(edge[0] * header[1] - edge[1] * header[0], 0.0,
                        abs_tol=1e-9)

    # The branch leaves the fitting's outer face, clear of the header
    # centreline, rather than starting on it.
    assert len(spy.lines) == 1
    start, end = spy.lines[0]
    assert end == branch
    assert start == face and start[1] > centre[1] + 1.0


def test_olet_branch_centreline_is_suppressed_with_nothing_on_the_outlet():
    """A bare outlet gets the boss and nothing else.

    The branch point says where the outlet faces, not that anything is piped
    to it, so drawing a centreline out to it left long stubs running off
    spare olets into empty sheet -- which a fabricator reads as "pipe
    continues here".
    """
    from pcf.render import Projector, RenderOptions, _draw_olet

    proj = Projector(RenderOptions())
    centre, branch, header = (0.0, 0.0), (0.0, 40.0), (10.0, 5.0)

    spy = _SymbolSpy()
    face = _draw_olet(spy, proj, centre, branch, header,
                      branch_connected=False)

    # The boss is untouched -- it is only the centreline that goes.
    assert len(spy.polylines) == 1 and len(spy.polylines[0]) == 4
    assert not spy.lines
    # The callout still has the outer face to hang a leader off.
    assert face[1] > centre[1] + 1.0


def test_olet_outlet_connection_is_read_from_the_model(example_path, tmp_path):
    """Whether the branch is drawn is decided by the model, not the record."""
    from pcf import load
    from pcf.render import _olet_branch_connected

    # The demo spool's weld-o-let is spare: BRANCH1-POINT, nothing on it.
    doc = load(example_path)
    olet = next(c for c in doc.real_components() if c.type == "TEE-SET-ON")
    assert _olet_branch_connected(doc) == set()

    # Land a pipe on that exact outlet and the centreline comes back.
    bx, by, bz = olet.branch1_points[0].xyz
    stub = (f"PIPE\n"
            f"    END-POINT  {bx:.4f}  {by:.4f}  {bz:.4f}  1.0000  PL\n"
            f"    END-POINT  {bx + 12:.4f}  {by:.4f}  {bz:.4f}  1.0000  PL\n"
            f"    ITEM-CODE  3\n"
            f"    ITEM-DESCRIPTION  Pipe-A53-CS-SCH40\n"
            f"    FABRICATION-ITEM\n")
    text = example_path.read_text(encoding="utf-8")
    # Components live above the MATERIALS catalogue, not after it.
    text = text.replace("MATERIALS\n", stub + "MATERIALS\n", 1)
    piped = tmp_path / "piped.pcf"
    piped.write_text(text, encoding="utf-8")
    doc2 = load(piped)
    olet2 = next(c for c in doc2.real_components() if c.type == "TEE-SET-ON")
    assert id(olet2) in _olet_branch_connected(doc2)


_ECCENTRIC_SPOOL = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-BOLT-LENGTH INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ECC-LINE
    PIPING-SPEC  CS150
PIPE
    END-POINT  -12.0000  0.0000  0.0000  8.0000  BW
    END-POINT  0.0000  0.0000  0.0000  8.0000  BW
    ITEM-CODE  1
REDUCER-ECCENTRIC
    END-POINT  0.0000  0.0000  0.0000  8.0000  BW
    END-POINT  6.0000  0.0000  -1.0000  6.0000  BW
    FLAT-DIRECTION  DOWN
    ITEM-CODE  2
PIPE
    END-POINT  6.0000  0.0000  -1.0000  6.0000  BW
    END-POINT  18.0000  0.0000  -1.0000  6.0000  BW
    ITEM-CODE  3
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
ITEM-CODE  2
    DESCRIPTION  Reducer Eccentric (BW)
ITEM-CODE  3
    DESCRIPTION  Pipe-A53-CS-SCH40
"""


def test_eccentric_reducer_flat_side_comes_from_size_and_centreline():
    """The flat is an edge parallel to the run, on the side the small end
    leans towards -- and that side is measured, not read off an attribute.

    Built on the chord between its own two weld ends instead, the body leant
    across the pipeline by the eccentric offset and came out a rhomboid with
    no flat side at all.
    """
    from pcf.model import AttrLine, Component
    from pcf.render import (Projector, RenderOptions, _draw_reducer, _v2_len,
                            _v2_mid, _v2_norm, _v2_sub)

    proj = Projector(RenderOptions())
    # 8x6 running +X, small end dropped 1" -- so the flat faces down. No
    # FLAT-DIRECTION here on purpose: the geometry has to be enough.
    comp = Component("REDUCER-ECCENTRIC", [
        AttrLine("    END-POINT  0.0000  0.0000  0.0000  8.0000  BW"),
        AttrLine("    END-POINT  6.0000  0.0000  -1.0000  6.0000  BW"),
    ])
    run = ((0.0, 0.0, 0.0), (-12.0, 0.0, 0.0))     # the 8" pipe it welds to
    eps = [proj.page(p.xyz) for p in comp.end_points]

    spy = _SymbolSpy()
    _draw_reducer(spy, proj, comp, eps, run)

    assert len(spy.polylines) == 1
    quad = spy.polylines[0]
    assert len(quad) == 4
    flat, small_face, slope, big_face = (
        (quad[i], quad[(i + 1) % 4]) for i in range(4))

    axis = _v2_norm(_v2_sub(proj.page(run[0]), proj.page(run[1])))

    def sin_to_run(edge):
        e = _v2_norm(_v2_sub(edge[1], edge[0]))
        return abs(e[0] * axis[1] - e[1] * axis[0])

    # Faces across the pipeline, each its own end's width.
    assert _v2_len(_v2_sub(*big_face)) == pytest.approx(3.8, abs=1e-6)
    assert _v2_len(_v2_sub(*small_face)) == pytest.approx(1.8, abs=1e-6)
    # ...and lying on the *vertical* isometric plane, because this reducer is
    # flat on the bottom. A screen perpendicular would score 1.0 here and lie
    # on no iso plane at all, which read as a flat mark pasted onto the
    # picture rather than a fitting sitting on the pipe.
    down = _v2_norm(_v2_sub(proj.raw((0.0, 0.0, -1.0)), proj.raw((0.0, 0.0, 0.0))))
    for face in (big_face, small_face):
        edge = _v2_norm(_v2_sub(face[1], face[0]))
        assert abs(edge[0] * down[0] + edge[1] * down[1]) == pytest.approx(
            1.0, abs=1e-6)
    # One long edge flat along the run, the other sloping. Both are needed:
    # a body square to the run but tapered on both sides is a concentric.
    assert sin_to_run(flat) == pytest.approx(0.0, abs=1e-6)
    assert sin_to_run(slope) > 0.1

    # ...and the flat is on the side the small centreline leans towards.
    down = _v2_sub(proj.raw((0.0, 0.0, -1.0)), proj.raw((0.0, 0.0, 0.0)))
    flat_mid, slope_mid = _v2_mid(*flat), _v2_mid(*slope)
    towards = _v2_sub(flat_mid, slope_mid)
    assert towards[0] * down[0] + towards[1] * down[1] > 0


def test_run_axis_at_takes_the_leg_you_are_standing_on():
    """Reducers weld straight onto elbows and tees, and those fittings'
    end-to-end chords are not run directions -- an elbow's is the diagonal
    across the bend. Taking one blindly aimed the reducer off the pipe."""
    from pcf.model import AttrLine, Component
    from pcf.render import _run_axis_at

    elbow = Component("ELBOW", [
        AttrLine("    END-POINT  0.0000  0.0000  0.0000  4.0000  BW"),
        AttrLine("    END-POINT  6.0000  6.0000  0.0000  4.0000  BW"),
        AttrLine("    CENTRE-POINT  0.0000  6.0000  0.0000"),
    ])
    # Arriving at the first weld end: the leg runs out to the corner, i.e.
    # along +Y -- not the 45-degree chord between the two ends.
    assert _run_axis_at(elbow, (0.0, 0.0, 0.0), 0.1) == (
        (0.0, 0.0, 0.0), (0.0, 6.0, 0.0))
    assert _run_axis_at(elbow, (6.0, 6.0, 0.0), 0.1) == (
        (6.0, 6.0, 0.0), (0.0, 6.0, 0.0))
    assert _run_axis_at(elbow, (99.0, 0.0, 0.0), 0.1) is None

    tee = Component("TEE", [
        AttrLine("    END-POINT  0.0000  0.0000  0.0000  6.0000  BW"),
        AttrLine("    END-POINT  12.0000  0.0000  0.0000  6.0000  BW"),
        AttrLine("    CENTRE-POINT  6.0000  0.0000  0.0000"),
        AttrLine("    BRANCH1-POINT  6.0000  0.0000  4.0000  4.0000  BW"),
    ])
    # On the run, the run; on the branch, the branch.
    assert _run_axis_at(tee, (0.0, 0.0, 0.0), 0.1) == (
        (0.0, 0.0, 0.0), (12.0, 0.0, 0.0))
    assert _run_axis_at(tee, (6.0, 0.0, 4.0), 0.1) == (
        (6.0, 0.0, 0.0), (6.0, 0.0, 4.0))


def test_eccentric_offset_survives_the_not_to_scale_warp(tmp_path):
    """The warp stretches short runs to be visible; a reducer's centreline
    offset is not a run, and stretching it bent the pipeline by seven times
    the real offset at every eccentric reducer."""
    from pcf import load
    from pcf.render import (_build_nts_warp, _eccentric_offset_pairs,
                            _reducer_runs)

    path = tmp_path / "ecc.pcf"
    path.write_text(_ECCENTRIC_SPOOL, encoding="utf-8")
    doc = load(path)

    runs = _reducer_runs(doc)
    reducer = next(c for c in doc.real_components()
                   if c.type == "REDUCER-ECCENTRIC")
    assert id(reducer) in runs, "reducer did not find the run it welds into"

    keep = _eccentric_offset_pairs(doc, runs)
    assert keep[2] == {(-1.0, 0.0)}, "the 1\" drop across Z is what to protect"
    assert not keep[0] and not keep[1], "only the across-run axis is protected"

    pts = [p.xyz for c in doc.real_components() for p in c.all_points()]
    args = (pts, 1.0, 8.0, 70.0, 0.3)

    def z_gap(warp):
        return abs(warp((0.0, 0.0, 0.0))[2] - warp((0.0, 0.0, -1.0))[2])

    # Left to itself the warp inflates the 1" offset to its minimum span.
    assert z_gap(_build_nts_warp(*args)) == pytest.approx(8.0)
    # Protected, it stays the 1" it actually is.
    assert z_gap(_build_nts_warp(*args, keep)) == pytest.approx(1.0)

    # ...and it stays protected when something else on the sheet sits at a
    # coordinate *between* the reducer's two ends. The guard used to want the
    # two values adjacent in the sorted set, so any third z in the gap split
    # it in two, neither half matched the pair, and the offset was inflated
    # to two full minimum spans -- which is what tore the reducer symbol off
    # the small side of its own run on the real sheets.
    crowded = pts + [(0.0, 0.0, -0.4)]
    args = (crowded, 1.0, 8.0, 70.0, 0.3)
    assert z_gap(_build_nts_warp(*args)) == pytest.approx(16.0)
    assert z_gap(_build_nts_warp(*args, keep)) == pytest.approx(1.0)


def test_reducer_body_lands_on_both_of_its_weld_ends():
    """The symbol has to touch the runs it joins, at both ends.

    The body used to be built out along a neighbour's axis to
    ``big + axis * reach`` -- the small end merely *projected* onto that axis
    -- so on any sheet where the small end was genuinely off the axis the tip
    landed where the pipeline was not, and the fitting drew as a thin wedge
    floating clear of the small-bore run. On one real sheet the gap was 10 mm.
    """
    from pcf import load
    from pcf.render import (Projector, RenderOptions, _draw_reducer,
                            _reducer_runs, _v2_len, _v2_sub)
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "ecc.pcf"
        path.write_text(_ECCENTRIC_SPOOL, encoding="utf-8")
        doc = load(path)

    proj = Projector(RenderOptions())
    comp = next(c for c in doc.real_components()
                if c.type == "REDUCER-ECCENTRIC")
    run = _reducer_runs(doc)[id(comp)]
    eps = [proj.page(p.xyz) for p in comp.end_points]

    spy = _SymbolSpy()
    _draw_reducer(spy, proj, comp, eps, run)
    quad = spy.polylines[0]

    def gap_to_body(point):
        """Distance from a weld end to the nearest point of the outline."""
        best = float("inf")
        for a, b in zip(quad, quad[1:] + quad[:1]):
            d = _v2_sub(b, a)
            length = _v2_len(d)
            if length < 1e-9:
                continue
            t = ((point[0] - a[0]) * d[0] + (point[1] - a[1]) * d[1]) / length ** 2
            t = max(0.0, min(1.0, t))
            foot = (a[0] + d[0] * t, a[1] + d[1] * t)
            best = min(best, _v2_len(_v2_sub(point, foot)))
        return best

    for end in eps:
        assert gap_to_body(end) == pytest.approx(0.0, abs=1e-6)


def test_olet_trade_names_are_classified_as_olets():
    """Exporters ship branch bosses under their trade names, none of which
    start with "OLET" -- so they fell through to OTHER and drew as a line."""
    from pcf.skeys import classify

    for name in ("WELDOLET", "SOCKOLET", "THREDOLET", "THREAD-O-LET",
                 "NIPOLET", "LATROLET", "TEE-SET-ON"):
        assert classify(name) == "OLET", name
    # ... without dragging in everything that merely sounds similar.
    assert classify("OUTLET") != "OLET"
    assert classify("INLET-NOZZLE") != "OLET"
    assert classify("TEE") == "TEE"


def test_spool_label_keeps_whitespace_off_the_run():
    """Not intersecting the pipe is too low a bar for a spool label.

    A box whose edge grazes a centreline scores clean and is accepted at the
    shortest leader, so labels came out legible but crowded onto the run they
    name. ``clearance`` widens the box for the geometry test only.
    """
    import math

    from pcf.render import _Canvas

    def gap(box, seg):
        """Distance from a box to a segment, by sampling."""
        bx, by, bw, bh = box
        (px, py), (qx, qy) = seg
        out = math.inf
        for i in range(101):
            t = i / 100
            x, y = px + t * (qx - px), py + t * (qy - py)
            out = min(out, math.hypot(max(bx - x, 0, x - (bx + bw)),
                                      max(by - y, 0, y - (by + bh))))
        return out

    # The run the label names, and another line parked just beyond where the
    # shortest leader puts the box -- the crowded case, which is the one that
    # matters. A wide open sheet places well either way.
    run = ((0.0, 100.0), (400.0, 100.0))
    other = ((0.0, 85.0), (400.0, 85.0))

    def place(clearance):
        pdf = fpdf.FPDF(orientation="L", unit="mm", format="A3")
        pdf.add_page()
        canvas = _Canvas(pdf, bounds=(0.0, 0.0, 400.0, 200.0))
        canvas.line(*run, width=0.55)
        canvas.line(*other, width=0.55)
        w, h = 30.0, 5.0
        pos = canvas.place_label((200.0, 100.0), w, h, (200.0, 190.0),
                                 min_leader=12.0, avoid_geometry=True,
                                 clearance=clearance)
        box = (pos[0] - w / 2, pos[1] - h / 2, w, h)
        return min(gap(box, run), gap(box, other))

    # Without a clearance the placer takes the shortest leader that merely
    # fails to intersect, and comes to rest hard against the other line.
    assert place(0.0) < 1.0
    # With one, it has to keep real whitespace from both.
    assert place(2.2) >= 2.2


class _InkSpy:
    """Records what is drawn *and in what colour*, without a real page."""

    class _Pdf:
        def __init__(self, owner):
            self._owner = owner

        def set_draw_color(self, r, g=None, b=None):
            self._owner.colour = (r, r if g is None else g, r if b is None else b)

        @contextlib.contextmanager
        def local_context(self):
            was = self._owner.colour
            try:
                yield self
            finally:
                self._owner.colour = was

    def __init__(self):
        self.colour = (0, 0, 0)
        self.pdf = self._Pdf(self)
        self.lines = []          # (a, b, colour)
        self.polylines = []

    def line(self, a, b, width=0.4, record=True):
        self.lines.append((a, b, self.colour))

    def polyline(self, pts, width=0.4, close=False, record=True):
        self.polylines.append(list(pts))

    def dot(self, centre, r=0.8):
        pass


def test_flange_face_leaves_a_gasket_gap():
    """Two flanges bolted together must not draw as one bar.

    Their faces are the same point in the model, so both face bars landed on
    it and the joint read as a single flange rather than two faces with a
    gasket between them. Each bar now stands back from the face, with a white
    knockout across the face itself: black | white | black.
    """
    from pcf.model import AttrLine, Component
    from pcf.render import (Projector, RenderOptions, _draw_flange,
                            _FLANGE_GASKET_GAP_MM, _v2_len, _v2_mid, _v2_sub)

    proj = Projector(RenderOptions())
    face = proj.page((15.0, 0.0, 0.0))          # the bolted joint
    backs = [proj.page((12.0, 0.0, 0.0)), proj.page((18.0, 0.0, 0.0))]

    spy = _InkSpy()
    for back in backs:
        comp = Component("COUPLING", [AttrLine(
            "    ITEM-DESCRIPTION  304 Sch.40 Weld Neck Flange RF STD #150")])
        _draw_flange(spy, proj, back, face, comp, face_first=False,
                     bar_mm=2 * 6.0)

    bars = [(a, b) for a, b, colour in spy.lines
            if colour == (0, 0, 0) and _v2_len(_v2_sub(a, b)) > 6.0]
    assert len(bars) == 2, "a bolted pair draws two face bars, one per half"

    # Neither bar sits on the face, and they fall on opposite sides of it.
    offsets = []
    for bar in bars:
        mid = _v2_mid(*bar)
        assert _v2_len(_v2_sub(mid, face)) == pytest.approx(
            _FLANGE_GASKET_GAP_MM, abs=1e-6)
        offsets.append(_v2_sub(mid, face))
    assert offsets[0][0] * offsets[1][0] + offsets[0][1] * offsets[1][1] < 0

    # ...and the face itself is knocked out white, so nothing drawn earlier
    # through the joint fills the gap back in.
    assert any(colour == (255, 255, 255) for _a, _b, colour in spy.lines)


_OLET_AT_MIDPOINT_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE MID-OLET-LINE
    PIPING-SPEC  CS150
PIPE
    END-POINT  0.0000  0.0000  0.0000  6.0000  BW
    END-POINT  240.0000  0.0000  0.0000  6.0000  BW
    ITEM-CODE  1
TEE-SET-ON
    END-POINT  120.0000  0.0000  0.0000  6.0000  BW
    BRANCH1-POINT  120.0000  0.0000  12.0000  1.0000  BW
    CENTRE-POINT  120.0000  0.0000  0.0000
    SKEY TESO
    ITEM-CODE  2
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
ITEM-CODE  2
    DESCRIPTION  Thread-o-let, 3000#, 304 SS, ASTM A182
"""

_CLEAR_PIPE_PCF = _OLET_AT_MIDPOINT_PCF.replace(
    "TEE-SET-ON\n"
    "    END-POINT  120.0000  0.0000  0.0000  6.0000  BW\n"
    "    BRANCH1-POINT  120.0000  0.0000  12.0000  1.0000  BW\n"
    "    CENTRE-POINT  120.0000  0.0000  0.0000\n",
    "TEE-SET-ON\n"
    "    END-POINT  20.0000  0.0000  0.0000  6.0000  BW\n"
    "    BRANCH1-POINT  20.0000  0.0000  12.0000  1.0000  BW\n"
    "    CENTRE-POINT  20.0000  0.0000  0.0000\n")


def _pipe_callout(pcf_text, tmp_path, name):
    from pcf import parse_document
    from pcf.render import _ANCHOR_CLEARANCE_MM

    result = render_pdf(parse_document(pcf_text), tmp_path / name,
                        RenderOptions())
    pipe = next(c for c in result.callouts if c.kind == "pipe")
    blockers = [(c.anchor_x_mm, c.anchor_y_mm) for c in result.callouts
                if c.kind == "material"]
    blockers += [(w.x_mm, w.y_mm) for w in result.welds]
    return pipe, blockers, _ANCHOR_CLEARANCE_MM


def test_pipe_callout_anchor_avoids_a_fitting_at_the_midpoint(tmp_path):
    """A pipe's leader must not land on the olet welded into its middle.

    The anchor was hard-wired to the midpoint of the projected body, and a
    midpoint is exactly where a branch tends to be. `place_label` could move
    the box but never the foot, so the leader pointed straight at the olet
    symbol and its weld dot, with the balloon squeezed between the olet's own
    number and the spool label.
    """
    import math

    pipe, blockers, clearance = _pipe_callout(
        _OLET_AT_MIDPOINT_PCF, tmp_path, "olet.pdf")
    foot = (pipe.anchor_x_mm, pipe.anchor_y_mm)

    assert blockers, "fixture should put something on the run to avoid"
    assert all(math.dist(foot, p) >= clearance for p in blockers), \
        f"leader foot {foot} still lands on {blockers}"


def test_pipe_callout_still_uses_the_midpoint_when_it_is_clear(tmp_path):
    """Moving the foot is the escape route, not the default.

    Sheets that read fine today must not be churned: the midpoint is offered
    first and wins on a tie, so a clear run keeps the placement it had.
    """
    from pcf import parse_document
    from pcf.render import Projector, _v2_mid

    pipe, _blockers, _clearance = _pipe_callout(
        _CLEAR_PIPE_PCF, tmp_path, "clear.pdf")

    doc = parse_document(_CLEAR_PIPE_PCF)
    result = render_pdf(doc, tmp_path / "clear2.pdf", RenderOptions())
    # Rendering twice is deterministic, which is the property that matters
    # here as much as the position itself.
    again = next(c for c in result.callouts if c.kind == "pipe")
    assert (again.anchor_x_mm, again.anchor_y_mm) == (pipe.anchor_x_mm,
                                                      pipe.anchor_y_mm)

    # The foot is the midpoint of the run, not a quarter point: it is halfway
    # between the two ends along the page.
    from pcf.render import _pipe_anchor_options
    comp = next(c for c in doc.real_components() if c.type == "PIPE")
    proj = Projector(RenderOptions())
    options = _pipe_anchor_options(comp, proj)
    ends = [proj.page(p.xyz) for p in comp.end_points]
    assert options[0] == pytest.approx(_v2_mid(*ends), abs=1e-9)
    assert len(options) == 3


def test_the_sheet_has_one_reading_size():
    """Dimension values and title-block entries read at the fab-label size.

    They were 6.0 and 6.5 against the label's 8, which read as small print --
    on a shop floor at arm's length, the numbers a fitter works from were the
    hardest thing on the sheet to read. Balloons stay smaller on purpose:
    their box is sized to their text.
    """
    from pcf.render import (_CALLOUT_FONT, _DIM_FONT, _SHEET_FONT,
                            _TITLE_LABEL_FONT)

    assert _DIM_FONT == _SHEET_FONT
    assert _TITLE_LABEL_FONT < _SHEET_FONT
    assert _CALLOUT_FONT < _SHEET_FONT


def test_title_block_values_are_trimmed_to_the_column_not_a_char_count(tmp_path):
    """A real drawing number has to survive the title block.

    The value was cut at a fixed 52 characters, chosen against a smaller
    font, so every Brewster sheet printed "...COOLING TOWER-01 02-16-2" with
    most of the column still empty.
    """
    from pcf.render import _fit_text

    pdf = fpdf.FPDF(unit="mm", format=(279.4, 431.8))
    pdf.add_page()
    pdf.set_font("Helvetica", size=8.0)

    long_no = "12.5878 - BREWSTER CHEESE - COOLING TOWER-01 02-16-2023 14-20-53_SHT_8"
    assert len(long_no) > 52
    # The real column is ~170 mm wide; the whole number fits and is untouched.
    assert _fit_text(pdf, long_no, 170.0) == long_no
    # A genuinely over-long value is cut to the measured width, with an
    # ellipsis, and never returns something wider than the column.
    trimmed = _fit_text(pdf, long_no, 40.0)
    assert trimmed.endswith("...") and trimmed != long_no
    assert pdf.get_string_width(trimmed) <= 40.0


def test_flange_bars_on_one_joint_pick_the_same_iso_plane():
    """Both halves of a bolted pair must put their face bar on one plane.

    When a run lies along an iso axis -- the common case -- the other two are
    both exactly 30 degrees off perpendicular and score identically, so the
    winner rests entirely on the tie break. The two halves arrive pointing at
    each other, differing only in the last few digits, and at the old 1e-6
    band that noise chose *different* axes: the bars came out 60 degrees
    apart and drew an X across the joint.
    """
    from pcf.render import (Projector, RenderOptions, _iso_cross_dir,
                            _v2_norm)

    proj = Projector(RenderOptions())
    picks = {_iso_cross_dir(proj, _v2_norm((0.8660254, 0.5)))}
    for dx, dy in ((0.0, 0.0), (3.1e-5, -2e-5), (-4e-5, 1.5e-5)):
        picks.add(_iso_cross_dir(proj, _v2_norm((-0.8660254 + dx, -0.5 + dy))))
    assert len(picks) == 1, picks
    # ...and it is the upright one, which is how a flange is read by hand.
    assert picks.pop() == pytest.approx((0.0, -1.0), abs=1e-9)


def test_quadrants_render(example_doc, tmp_path):
    for quadrant in ("NE", "NW", "SW", "SE"):
        result = render_pdf(example_doc, tmp_path / f"{quadrant}.pdf",
                            RenderOptions(quadrant=quadrant))
        assert result.pdf_path.is_file()


def test_dimension_inference_landmarks(example_doc):
    dims = infer_dimensions(example_doc)
    assert dims
    landmarks = {d.landmark_from for d in dims} | {d.landmark_to for d in dims}
    assert "ELL CENTER" in landmarks
    assert "BRANCH CL" in landmarks
    # ids are stable across runs
    again = infer_dimensions(example_doc)
    assert sorted(d.id for d in dims) == sorted(d.id for d in again)


def test_landmarks_are_fitting_centres_not_component_ends(example_doc):
    """Ell/tee CENTRES win; pipe, weld and fitting ends are not landmarks."""
    from pcf.dims import _collect_landmarks

    landmarks = _collect_landmarks(example_doc)
    by_name = {lm.name: lm.point for lm in landmarks}

    # The elbow is dimensioned to its tangent-intersection corner, never to
    # either of its weld ends.
    assert by_name["ELL CENTER"] == (0.0, 66.0625, 100.0)
    # The olet is dimensioned to its branch centreline on the header.
    assert by_name["BRANCH CL"] == (0.0, 66.0625, 130.0)
    # The flange is dimensioned to its FL face, not the PL end it is welded on.
    assert by_name["FLG FACE"] == (0.0, 0.0, 100.0)
    # The cap contributes its closed end only -- not both ends, which used to
    # produce a dimension of the cap's own catalogue length.
    assert by_name["CAP"] == (0.0, 66.0625, 152.5625)
    assert len(landmarks) == 4

    # Every pipe/weld end in this spool is welded shut, so nothing else is a
    # landmark, and no dimension measures a fitting's own length.
    points = {lm.point for lm in landmarks}
    assert (0.0, 60.0625, 100.0) not in points     # elbow's weld end
    assert (0.0, 3.5, 100.0) not in points         # flange's welded end
    assert (0.0, 66.0625, 150.0625) not in points  # cap's welded end


def test_centres_survive_when_crowded():
    """A tight pair of ell centres is dimensioned, not thinned away."""
    from pcf.dims import RANK_CENTRE, RANK_END, _Landmark, _thin_by_rank

    ell_a = _Landmark((0.0, 0.0, 0.0), "ELL CENTER", RANK_CENTRE)
    ell_b = _Landmark((0.0, 3.0, 0.0), "ELL CENTER", RANK_CENTRE)
    stub = _Landmark((0.0, 3.4, 0.0), "LINE END", RANK_END)

    # Peers both survive however close they sit -- back-to-back elbows are a
    # real offset the fitter has to build.
    peers = _thin_by_rank([(0.0, ell_a), (3.0, ell_b)], min_span=10.0)
    assert [lm.name for _t, lm in peers] == ["ELL CENTER", "ELL CENTER"]

    # A lesser landmark crowding a centre is absorbed by it, not the reverse.
    mixed = _thin_by_rank([(0.0, ell_a), (3.4, stub)], min_span=10.0)
    assert [lm.name for _t, lm in mixed] == ["ELL CENTER"]

    # ... and a centre displaces a lesser landmark it crowds.
    displaced = _thin_by_rank([(0.0, stub), (0.4, ell_a)], min_span=10.0)
    assert [lm.name for _t, lm in displaced] == ["ELL CENTER"]


def test_collinear_pipes_merge_into_one_leg(example_doc):
    """A run chopped up by welds dimensions end landmark to end landmark."""
    dims = infer_dimensions(example_doc)
    spans = {(d.landmark_from, d.landmark_to) for d in dims}
    # flange face -> ell centre spans the pipe, the shop weld and the flange
    # neck in a single dimension.
    assert ("FLG FACE", "ELL CENTER") in spans
    assert ("ELL CENTER", "BRANCH CL") in spans
    assert ("BRANCH CL", "CAP") in spans
    # No dimension runs between two of the same landmark kind here, and none
    # measures a component's own length.
    assert all(d.p_from != d.p_to for d in dims)


def test_pipeless_spool_is_dimensioned_to_its_flange_faces():
    """A flange bolted straight to a fitting is a length of line too.

    Legs used to be collected from pipe axes alone, so a spool with no pipe
    in it -- two flanges on an elbow, ordinary on short tie-ins -- had
    nothing to chain its landmarks along and went out with no dimensions at
    all, even though its flange faces were already landmarks.
    """
    from pcf import parse_document

    doc = parse_document(_PIPELESS_SPOOL_PCF)
    dims = infer_dimensions(doc)
    assert len(dims) == 2                       # one per leg of the ell
    for dim in dims:
        assert {dim.landmark_from, dim.landmark_to} == {"FLG FACE", "ELL CENTER"}
        assert dim.computed_text(doc.units_coords) == '12 9/16"'


def test_no_dimension_measures_a_components_own_length():
    """A flange's 3 1/2" body is a catalogue number, not a shop dimension.

    Its gasket face is the landmark; the welded end must not come in behind
    it as an open end, or the pair would dimension the flange itself. Same
    rule that already keeps a valve's face-to-face off the sheet.
    """
    from pcf import parse_document
    from pcf.dims import _collect_landmarks

    # Strip the pipe: the second flange's welded end is now genuinely open.
    doc = parse_document(_PIPELESS_SPOOL_PCF)
    names = [lm.name for lm in _collect_landmarks(doc)]
    assert sorted(names) == ["ELL CENTER", "FLG FACE", "FLG FACE"]
    assert all(d.computed_text(doc.units_coords) != '3 1/2"'
               for d in infer_dimensions(doc))


def test_reducer_is_dimensioned_on_both_sides_and_across():
    """A reducer is where the line changes size -- the shop lays out to it.

    It carries no landmark at all until now, so whichever leg it sat on had
    one fewer point to chain to and the leg past it went out bare. Its two
    ends are separate landmarks precisely because an eccentric reducer puts
    them on two parallel centrelines, one per leg.

    The reducer's own body is dimensioned too -- the one component whose body
    is not a catalogue number to be left off the sheet, because the size
    change is laid out. See ``_reducer_body_dimensions``.
    """
    from pcf import parse_document

    doc = parse_document(_ECCENTRIC_SPOOL_PCF)
    dims = infer_dimensions(doc)
    spans = {(d.landmark_from, d.landmark_to) for d in dims}
    assert spans == {("RED LG", "FLG FACE"), ("FLG FACE", "RED SM"),
                     ("RED LG", "RED SM")}


def test_reducer_body_dimension_is_axial_not_diagonal():
    """An eccentric reducer's callout is its face-to-face along the run.

    The two faces are on parallel centrelines, so the straight line between
    them is longer than the reducer is -- the user asked for the longest of
    the two legs the offset makes, which is the axial one, not the diagonal
    across both.
    """
    from pcf import parse_document
    from pcf.dims import _reducer_ends
    from pcf.skeys import classify
    from pcf import geometry

    doc = parse_document(_ECCENTRIC_SPOOL_PCF)
    body = next(d for d in infer_dimensions(doc)
                if (d.landmark_from, d.landmark_to) == ("RED LG", "RED SM"))
    reducer = next(c for c in doc.real_components()
                   if classify(c.type) == "REDUCER")
    big, small = (e[0] for e in _reducer_ends(reducer))
    diagonal = geometry.dist(big, small)
    axial = geometry.dist(body.p_from, body.p_to)
    assert axial < diagonal                     # the offset is left out of it
    assert body.p_from == big
    # ...and it is the axial leg exactly: the two make a right angle.
    across = geometry.dist(body.p_to, small)
    assert abs(axial ** 2 + across ** 2 - diagonal ** 2) < 1e-6


def test_detached_group_gets_its_own_overall_dimension():
    """Two disjoint spools on one sheet: each is dimensioned, neither across.

    The overall-extent fallback used to fire only when the *whole sheet* had
    produced nothing, and to refuse outright whenever more than one connected
    group was present -- so a laid-out run plus a detached flange-and-reducer
    stub left the stub with no dimension at all.
    """
    from pcf import parse_document

    doc = parse_document(_ECCENTRIC_SPOOL_PCF + _LOOSE_PAIR_PCF)
    dims = infer_dimensions(doc)
    # The far-off pair is dimensioned within itself ...
    far = [d for d in dims if d.p_from[1] > 500 or d.p_to[1] > 500]
    assert len(far) == 1
    assert far[0].p_from[1] > 500 and far[0].p_to[1] > 500
    # ... and nothing is measured across the gap between the two groups.
    assert not [d for d in dims
                if (d.p_from[1] > 500) != (d.p_to[1] > 500)]


def test_ship_loose_item_is_not_dimensioned():
    """One landmark is nothing to lay out -- a loose flange gets no dims."""
    from pcf import parse_document

    doc = parse_document(_LOOSE_FLANGE_PCF)
    assert len(doc.real_components()) == 1
    assert infer_dimensions(doc) == []


def test_axis_screen_dirs_are_isometric():
    import math

    from pcf.render import Projector, _axis_screen_dirs

    east, north, up = _axis_screen_dirs(Projector(RenderOptions()))
    # Dimension leader bars follow these directions, so they must be the
    # three isometric axes: 30-degree plan lines and straight vertical.
    assert up == pytest.approx((0.0, -1.0))
    assert east == pytest.approx((math.cos(math.radians(30)), math.sin(math.radians(30))))
    assert north == pytest.approx((math.cos(math.radians(30)), -math.sin(math.radians(30))))


def test_offset_box_decomposition():
    from pcf.render import _offset_box_corners, _offset_box_edges

    # Two differing axes: dashed rectangle (4 corners, 4 edges).
    rect = _offset_box_corners((0.0, 0.0, 0.0), (3.0, 4.0, 0.0), [0, 1])
    assert len(rect) == 4
    assert len(_offset_box_edges(rect)) == 4
    assert rect[frozenset({0, 1})] == (3.0, 4.0, 0.0)

    # Three differing axes: dashed cuboid (8 corners, 12 edges).
    cube = _offset_box_corners((1.0, 1.0, 1.0), (2.0, 3.0, 4.0), [0, 1, 2])
    assert len(cube) == 8
    assert len(_offset_box_edges(cube)) == 12
    assert cube[frozenset({0, 1, 2})] == (3.0, 4.0, 5.0)


def test_skew_dimensions_render_offset_boxes(example_doc, tmp_path):
    sidecar = tmp_path / "skew.dims.json"
    sidecar.write_text(json.dumps({"dimensions": [
        # planar offset (X and Y differ) -> dashed rectangle, 2 leg dims
        {"kind": "manual", "from": [0.0, 10.0, 100.0], "to": [4.0, 50.0, 100.0]},
        # 3-axis offset -> dashed cuboid, 3 leg dims
        {"kind": "manual", "from": [0.0, 10.0, 100.0], "to": [4.0, 66.0625, 130.0]},
    ]}), encoding="utf-8")
    out = tmp_path / "skew.pdf"
    result = render_pdf(example_doc, out, RenderOptions(dims_sidecar=str(sidecar)))
    assert out.is_file() and out.stat().st_size > 1000
    assert len([d for d in result.dimensions if d.kind == "manual"]) == 2
    assert not result.warnings


def test_small_offset_still_gets_a_box_on_a_long_line():
    """Offset legs are judged on the page, not against the model diagonal.

    A few inches of roll in a run tens of feet long is far under the 1%
    readability threshold that governs whole dimensions. Judging the legs by
    that threshold collapsed the box and left one skewed line, which is how
    offset boxes went missing on big spools -- and it got the answer wrong
    in both directions, since the sheet is not-to-scale by default and the
    warp stretches exactly those short legs into plain view.
    """
    from pcf.render import (Projector, RenderOptions, _build_nts_warp,
                            _span_axes)

    points = [(0.0, 0.0, 0.0), (3.0, 480.0, 0.0)]
    roll = (3.0, 480.0, 0.0)      # 3" of roll across a 40' run
    gap = (0.0625, 480.0, 0.0)    # a modelled 1/16" weld root gap

    proj = Projector(RenderOptions(not_to_scale=False))
    proj.fit(points, (0.0, 0.0, 200.0, 200.0))
    # At true scale the roll really is sub-millimetre on the sheet, so it is
    # honestly reported as a single-axis run.
    assert _span_axes(proj, (0.0, 0.0, 0.0), roll, 1.0) == [1]

    # On the default not-to-scale sheet the same roll is drawn at nts_min_mm
    # and becomes a leg worth boxing and dimensioning.
    proj.warp = _build_nts_warp(points, proj.scale, 8.0, 70.0, 0.3)
    proj.fit(points, (0.0, 0.0, 200.0, 200.0))
    assert _span_axes(proj, (0.0, 0.0, 0.0), roll, 1.0) == [0, 1]
    # A root gap is a modelling artifact at any scale: the warp leaves gaps
    # this small alone, and the world floor rejects them regardless.
    assert _span_axes(proj, (0.0, 0.0, 0.0), gap, 1.0) == [1]


def _dim_geom(span_mm: float, text: str, direction=(0.0, -1.0)) -> dict:
    """Plan one dimension of a given drawn length along the projected E axis."""
    import math

    from pcf.render import _Canvas, _plan_dim_geometry

    pdf = fpdf.FPDF(orientation="L", unit="mm", format="A3")
    pdf.add_page()
    canvas = _Canvas(pdf, bounds=(0.0, 0.0, 400.0, 280.0))
    east = (math.cos(math.radians(30)), math.sin(math.radians(30)))
    a = (60.0, 120.0)
    b = (a[0] + span_mm * east[0], a[1] + span_mm * east[1])
    return _plan_dim_geometry(canvas, a, b, direction, 8.0, text)


def test_dimension_text_placement_follows_the_room_available():
    """The three standard treatments, chosen by how much line there is.

    Short dimensions are not a corner case on a fabrication iso -- nipples,
    weld gaps and reducer offsets all land there -- and forcing the text onto
    a line that cannot even carry its own arrows is how they came out
    illegible.
    """
    from pcf.render import _MIN_ARROWS_INSIDE_MM

    # Plenty of room: the value breaks the dimension line and sits in the gap.
    roomy = _dim_geom(60.0, "2'-6\"")
    assert roomy["style"] == "inline"
    assert len(roomy["segs"]) == 2          # the line, broken for the text
    assert roomy["leader"] is None

    # Enough for the arrows but not for the text between them: full line,
    # value leadered off the middle of it.
    tight = _dim_geom(8.0, "7 1/2\"")
    assert tight["style"] == "leader"
    assert len(tight["segs"]) == 1
    assert tight["leader"] == pytest.approx(
        ((tight["da"][0] + tight["db"][0]) / 2,
         (tight["da"][1] + tight["db"][1]) / 2))

    # Under four arrowheads of span the arrows go outside the goalposts,
    # opposing each other, and the value leads off the base of one.
    tiny = _dim_geom(_MIN_ARROWS_INSIDE_MM - 1.0, "1 1/2\"")
    assert tiny["style"] == "outside"
    axis = tiny["axis"]
    (tip_a, dir_a), (tip_b, dir_b) = tiny["arrows"]
    assert tip_a == tiny["da"] and tip_b == tiny["db"]
    # Barbs run outwards from each tip, so the heads point at each other.
    assert dir_a[0] * axis[0] + dir_a[1] * axis[1] == pytest.approx(-1.0)
    assert dir_b[0] * axis[0] + dir_b[1] * axis[1] == pytest.approx(1.0)
    assert tiny["leader"] is not None


def test_dimension_text_lies_on_the_callout_plane():
    """Text is sheared onto the iso plane, not merely rotated to the line.

    Rotation keeps the glyphs square to their own baseline, which reads as a
    flat label pasted onto an isometric picture. The baseline follows the
    dimension line and the glyph strokes follow the goalpost offset, so the
    letters sit on the plane the callout is drawn on.
    """
    import math

    from pcf.render import Projector, _axis_screen_dirs, _iso_text_frame

    east, north, up = _axis_screen_dirs(Projector(RenderOptions()))

    # A run along a plan axis, dimensioned with upright goalposts: the
    # baseline runs down the 30-degree axis and the strokes stand vertical.
    along, rise = _iso_text_frame(east, up)
    assert along == pytest.approx(east)
    assert rise == pytest.approx(up)

    for run, offset in ((east, up), (north, up), (up, east), (up, north),
                        (east, north), (north, east)):
        for run_sign in (1.0, -1.0):
            for off_sign in (1.0, -1.0):
                a = (run[0] * run_sign, run[1] * run_sign)
                d = (offset[0] * off_sign, offset[1] * off_sign)
                along, rise = _iso_text_frame(a, d)
                # Both directions stay on the plane the callout defines...
                assert along == pytest.approx(a) or along == pytest.approx(
                    (-a[0], -a[1]))
                assert rise == pytest.approx(d) or rise == pytest.approx(
                    (-d[0], -d[1]))
                # ... the letters never come out mirrored ...
                assert rise[0] * along[1] - rise[1] * along[0] > 0
                # ... and never upside down: left to right, or bottom to top
                # when the dimension is drawn dead vertical.
                assert along[0] > 1e-9 or (abs(along[0]) <= 1e-9 and along[1] < 0)
    assert math.isclose(math.hypot(*_iso_text_frame(east, up)[1]), 1.0)


def test_flange_bar_is_iso_skewed_and_on_the_face(example_doc, tmp_path):
    from pcf.dims import flange_face
    from pcf.geometry import ConnectivityGraph, model_tolerance
    from pcf.render import Projector, _axis_screen_dirs, _iso_cross_dir

    comps = example_doc.real_components()
    tol = model_tolerance(example_doc)
    graph = ConnectivityGraph(comps, tol)
    idx = next(i for i, c in enumerate(comps) if c.type == "FLANGE")
    # The bar goes on the FL (gasket) end, not the PL end welded to pipe.
    assert flange_face(comps[idx], comps, graph, idx, tol) == (0.0, 0.0, 100.0)

    # It is drawn along a projected world axis, so it lies on an isometric
    # plane instead of being screen-perpendicular to the run.
    proj = Projector(RenderOptions())
    east, north, up = _axis_screen_dirs(proj)
    assert _iso_cross_dir(proj, north) == up      # horizontal run -> upright bar
    assert _iso_cross_dir(proj, east) == up
    assert _iso_cross_dir(proj, up) == east       # riser -> 30-degree bar

    # The bar length tracks the option, which defaults to twice the standard
    # dimension offset.
    from pcf.dims import DEFAULT_OFFSET_MM

    assert RenderOptions().flange_bar_mm == 2 * DEFAULT_OFFSET_MM
    out = tmp_path / "flange.pdf"
    result = render_pdf(example_doc, out, RenderOptions(flange_bar_mm=20.0))
    assert out.is_file() and not result.warnings


def test_weld_neck_flange_typed_as_coupling_is_still_a_flange():
    """Real exports ship flanges as COUPLING records; the sheet must show them."""
    from pcf.skeys import classify, is_weld_coupling, looks_like_flange

    assert looks_like_flange("COUPLING", "Sch.80 Weld Neck Flange RF #300", "COCP")
    assert looks_like_flange("FLANGE", "Weld Neck Flange RF STD #150", "FLWN")
    assert not looks_like_flange("COUPLING", "Shop Weld - .0625", "COCP")
    assert not looks_like_flange("PIPE", "Pipe-A53-CS-SCH40", None)
    # A weld coupling is a weld and belongs in the weld table, not the BOM --
    # but "Weld Neck Flange" also contains the word, and matching on it alone
    # dropped those flanges off the BOM while they were still drawn.
    assert is_weld_coupling("COUPLING", "Shop Weld - .0625", "COCP")
    assert is_weld_coupling("COUPLING", "Field Weld - .0625", "COCP")
    assert not is_weld_coupling("COUPLING", "Weld Neck Flange RF STD #150", "COCP")
    assert not is_weld_coupling("PIPE", "Pipe-A53-CS-SCH40", None)
    # The record type itself is never rewritten; symbol dispatch, the cut
    # list and weld derivation all still see a COUPLING.
    assert classify("COUPLING") == "COUPLING"


def test_flanges_are_always_on_the_bom(tmp_path):
    """A flange is material: it counts even when exported as a COUPLING."""
    from pcf import parse_document

    doc = parse_document(_FLANGED_45_PCF)
    result = render_pdf(doc, tmp_path / "flanges.pdf", RenderOptions())
    flanges = [row for row in result.bom if row.cls == "FLANGE"]
    assert len(flanges) == 1
    assert flanges[0].qty == 2          # both ends of the spool
    assert flanges[0].description == "Weld Neck Flange RF STD #150"
    # ... and each BOM row is callable out on the face.
    assert "9" in {c.item for c in result.callouts if c.kind == "material"}
    # The shop-weld couplings stay out of the BOM and in the weld table.
    assert not [row for row in result.bom if "Shop Weld" in row.description]
    assert len(result.welds) == 2


_BACK_TO_BACK_ELLS_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ELLS-LINE
    PIPING-SPEC  CS150
PIPE
    END-POINT  33.0000  0.0000  0.0000  6.0000  BW
    END-POINT  9.0000  0.0000  0.0000  6.0000  BW
    ITEM-CODE  1
ELBOW
    END-POINT  9.0000  0.0000  0.0000  6.0000  BW
    END-POINT  0.0000  -9.0000  0.0000  6.0000  BW
    CENTRE-POINT  0.0000  0.0000  0.0000
    ITEM-CODE  2
ELBOW
    END-POINT  0.0000  -9.0000  0.0000  6.0000  BW
    END-POINT  0.0000  -18.0000  -9.0000  6.0000  BW
    CENTRE-POINT  0.0000  -18.0000  0.0000
    ITEM-CODE  2
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
ITEM-CODE  2
    DESCRIPTION  Elbow 90 LR (BW)
"""


def test_a_leg_made_only_of_fittings_is_still_dimensioned():
    """Two elbows welded back to back are an 18" offset with no pipe in it.

    Legs were seeded only from straight component bodies, and an elbow's
    end-to-end chord is the diagonal across the bend, so it was rightly
    excluded -- which left a fitting-only run establishing no leg at all.
    Nothing could then be dimensioned along it and the leg went out blank.
    Elbows now contribute their two *arms*, weld end out to the corner.
    """
    from pcf import parse_document
    from pcf.dims import infer_dimensions

    dims = infer_dimensions(parse_document(_BACK_TO_BACK_ELLS_PCF))
    spans = {(d.landmark_from, d.landmark_to) for d in dims}

    # The offset between the two ell centres -- the one that went missing.
    ell_to_ell = [d for d in dims
                  if d.landmark_from == "ELL CENTER" == d.landmark_to]
    assert len(ell_to_ell) == 1, spans
    a, b = ell_to_ell[0].p_from, ell_to_ell[0].p_to
    assert {a, b} == {(0.0, 0.0, 0.0), (0.0, -18.0, 0.0)}
    # ...and the drop off the second ell is dimensioned too.
    assert ("ELL CENTER", "LINE END") in spans


_BOLTED_PAIR_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE PAIR-LINE
    PIPING-SPEC  CS150
PIPE
    END-POINT  0.0000  0.0000  0.0000  4.0000
    END-POINT  12.0000  0.0000  0.0000  4.0000
    ITEM-CODE  1
COUPLING
    END-POINT  12.0000  0.0000  0.0000  4.0000
    END-POINT  15.0000  0.0000  0.0000  4.0000
    SKEY COCP
    ITEM-CODE  2
    ITEM-DESCRIPTION  304 Sch.40 Weld Neck Flange RF STD #150
COUPLING
    END-POINT  18.0000  0.0000  0.0000  4.0000
    END-POINT  15.0000  0.0000  0.0000  4.0000
    SKEY COCP
    ITEM-CODE  2
    ITEM-DESCRIPTION  304 Sch.40 Weld Neck Flange RF STD #150
PIPE
    END-POINT  18.0000  0.0000  0.0000  4.0000
    END-POINT  30.0000  0.0000  0.0000  4.0000
    ITEM-CODE  1
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
ITEM-CODE  2
    DESCRIPTION  304 Sch.40 Weld Neck Flange RF STD #150
"""


def test_bolted_flange_pair_faces_the_gasket_not_the_weld():
    """Both halves of a bolted pair put their face on the joint between them.

    Weld-neck flanges ship as COUPLING records, so each half of a pair saw
    the other as a run member and counted the gasket end as *welded* --
    putting its face bar on the back of the flange. Which half got it wrong
    came down to adjacency order, so one of a pair drew right and one drew
    backwards. Neither end carries a connection type here, exactly as the
    exports that show this do, so connectivity has to settle it.
    """
    from pcf import geometry, parse_document
    from pcf.dims import flange_face
    from pcf.skeys import looks_like_flange

    doc = parse_document(_BOLTED_PAIR_PCF)
    comps = doc.real_components()
    tol = geometry.model_tolerance(doc)
    graph = geometry.ConnectivityGraph(comps, tol)

    faces = [flange_face(c, comps, graph, i, tol)
             for i, c in enumerate(comps)
             if looks_like_flange(c.type, c.description, c.skey)]
    assert len(faces) == 2
    assert faces == [(15.0, 0.0, 0.0), (15.0, 0.0, 0.0)]


_SLOPE_ARROW_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ARROW-LINE
    PIPING-SPEC  CS150
PIPE
    END-POINT  0.0000  0.0000  0.0000  8.0000  PL
    END-POINT  120.0000  0.0000  0.0000  8.0000  PL
    ITEM-CODE  1
    WEIGHT  57.0
MISC-COMPONENT
    END-POINT  60.0000  0.0000  0.0000  8.0000  PL
    END-POINT  60.0000  0.0000  0.0000  8.0000  PL
    CENTRE-POINT  60.0000  0.0000  0.0000
    SKEY CHPL
    ITEM-CODE  9
    WEIGHT  0.0
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
ITEM-CODE  9
    DESCRIPTION  8 inch pipe slope arrow
"""


def test_slope_arrows_are_symbols_not_material(tmp_path):
    """A slope arrow is a drafting mark. It used to take a BOM row, an item
    number and a balloon -- asking a fabricator to buy one -- while drawing
    nothing, its two ends being the same point."""
    from pcf import parse_document

    doc = parse_document(_SLOPE_ARROW_PCF)
    result = render_pdf(doc, tmp_path / "arrow.pdf", RenderOptions())

    assert not [r for r in result.bom if "arrow" in r.description.lower()]
    assert "9" not in {c.item for c in result.callouts}
    # ...and the pipe it sits on is still counted, so this is not a blanket
    # drop of everything the exporter shipped as a MISC-COMPONENT.
    assert [r for r in result.bom if r.cls == "PIPE"]


_ARROW_MID_RUN_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ARROW-MID-LINE
    PIPING-SPEC  CS150
ELBOW
    END-POINT  9.0000  0.0000  0.0000  6.0000  BW
    END-POINT  0.0000  -9.0000  0.0000  6.0000  BW
    CENTRE-POINT  0.0000  0.0000  0.0000
    ITEM-CODE  2
PIPE
    END-POINT  9.0000  0.0000  0.0000  6.0000  BW
    END-POINT  231.0000  0.0000  0.0000  6.0000  BW
    ITEM-CODE  1
ELBOW
    END-POINT  231.0000  0.0000  0.0000  6.0000  BW
    END-POINT  240.0000  -9.0000  0.0000  6.0000  BW
    CENTRE-POINT  240.0000  0.0000  0.0000
    ITEM-CODE  2
MISC-COMPONENT
    END-POINT  120.0000  0.0000  0.0000  6.0000  PL
    END-POINT  120.0000  0.0000  0.0000  6.0000  PL
    CENTRE-POINT  120.0000  0.0000  0.0000
    SKEY CHPL
    ITEM-CODE  9
    WEIGHT  0.0
END-POSITION-OPEN
    CO-ORDS 120.0000 0.0000 0.0000
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
ITEM-CODE  2
    DESCRIPTION  Elbow 90 LR (BW)
ITEM-CODE  9
    DESCRIPTION  6 inch pipe slope arrow
"""


def test_slope_arrow_end_position_is_not_a_dimension_landmark():
    """A drafting mark mid-run is not where the line stops.

    The exporter drops flow and slope arrows wherever the drafter wanted
    them -- routinely the middle of a plain run -- and gives each one its own
    coincident END-POSITION-OPEN. Believing that record cut a single 20'-0"
    riser into two dimensions and a single sloped leg into three stacked
    offset boxes, because every fragment of a broken chain is an off-axis
    dimension that earns an offset box of its own.
    """
    from pcf import parse_document
    from pcf.dims import infer_dimensions

    dims = infer_dimensions(parse_document(_ARROW_MID_RUN_PCF))

    assert not [d for d in dims
                if (120.0, 0.0, 0.0) in (d.p_from, d.p_to)], \
        "the arrow's END-POSITION became a landmark and split the run"
    ell_to_ell = [d for d in dims
                  if d.landmark_from == "ELL CENTER" == d.landmark_to]
    assert len(ell_to_ell) == 1
    assert {ell_to_ell[0].p_from, ell_to_ell[0].p_to} == {
        (0.0, 0.0, 0.0), (240.0, 0.0, 0.0)}


def test_end_position_inside_a_body_is_not_a_terminus():
    """The general guard, for exports that do not name the arrow.

    A point sitting strictly inside a component's straight body has pipe
    running through it, whatever the record says.
    """
    from pcf import parse_document
    from pcf.dims import infer_dimensions

    # Same sheet, but the mark is described as a real fitting -- so
    # is_annotation_symbol() does not fire and only the interior-body rule
    # can save the dimension.
    unnamed = _ARROW_MID_RUN_PCF.replace("6 inch pipe slope arrow",
                                         "Sight Glass")
    dims = infer_dimensions(parse_document(unnamed))

    assert not [d for d in dims
                if (120.0, 0.0, 0.0) in (d.p_from, d.p_to)]


def test_a_run_that_really_stops_still_gets_its_landmark():
    """The blanket trust was added for a reason; do not undo it.

    A run dead-ending in a modelled field weld has material on one side of
    the END-POSITION only, so it is a terminus and still earns a LINE END.
    """
    from pcf import parse_document
    from pcf.dims import infer_dimensions

    # Move the record to the far weld end of the pipe, past the last elbow's
    # arm -- nothing continues beyond it.
    stops = _ARROW_MID_RUN_PCF.replace("CO-ORDS 120.0000 0.0000 0.0000",
                                       "CO-ORDS 240.0000 -9.0000 0.0000")
    dims = infer_dimensions(parse_document(stops))

    assert "LINE END" in {d.landmark_from for d in dims} | {
        d.landmark_to for d in dims}


def test_flat_45_run_is_skewed_off_vertical():
    """A flat 45-degree run must not draw on top of the risers.

    True isometric projects a run bearing 45/135/225/315 -- half along each
    plan axis -- to a dead vertical line, exactly what a riser draws. The
    skew tilts that run; elevation is untouched, so risers stay vertical.
    """
    import math

    from pcf.render import Projector

    def page_angle_from_vertical(proj, a, b):
        """Tilt of the drawn line off the page vertical, 0-90 degrees."""
        pa, pb = proj.raw(a), proj.raw(b)
        angle = abs(math.degrees(math.atan2(pb[0] - pa[0], pb[1] - pa[1])))
        return min(angle, 180.0 - angle)

    origin = (0.0, 0.0, 0.0)
    flat_45 = (10.0, -10.0, 0.0)      # flat to the ground, 45-degree bearing
    riser = (0.0, 0.0, 10.0)

    proj = Projector(RenderOptions())
    assert page_angle_from_vertical(proj, origin, flat_45) == pytest.approx(0.0)
    assert page_angle_from_vertical(proj, origin, riser) == pytest.approx(0.0)

    proj.set_skew(10.0)
    assert page_angle_from_vertical(proj, origin, flat_45) == pytest.approx(10.0)
    assert page_angle_from_vertical(proj, origin, riser) == pytest.approx(0.0)


def test_skew_only_applies_to_sheets_that_need_it():
    """Orthogonal spools -- the common case -- keep a textbook isometric."""
    from pcf import parse_document
    from pcf.render import (Projector, _draws_flat_run_vertically,
                            _straight_runs)

    def needs_skew(doc):
        comps = [(c, p.reference) for p in doc.pipelines
                 for c in p.real_components()]
        proj = Projector(RenderOptions())
        proj.fit([q.xyz for c, _ in comps for q in c.all_points()],
                 (0.0, 0.0, 200.0, 200.0))
        return _draws_flat_run_vertically(proj, _straight_runs(comps))

    assert needs_skew(parse_document(_FLANGED_45_PCF))
    # An elbow's end-to-end chord is a plan diagonal on any 90, but the
    # symbol turns at the corner and never draws it -- only real runs count.
    assert not needs_skew(parse_document(_FLANGED_45_PCF.replace(
        "    END-POINT  10.0000  -10.0000  0.0000  6.0000  PL",
        "    END-POINT  10.0000  0.0000  0.0000  6.0000  PL")))


# A two-flange spool whose pipe runs flat to the ground on a 45-degree
# bearing -- both fixes in one file. The flanges are COUPLING records, which
# is the dialect the dominant exporter emits for weld-neck flanges.
_FLANGED_45_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE FLAT-45-001
    PIPING-SPEC  CS150
COUPLING
    END-POINT  -3.5000  3.5000  0.0000  6.0000  FL
    END-POINT  0.0000  0.0000  0.0000  6.0000  PL
    SKEY COCP
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
COUPLING
    END-POINT  0.0000  0.0000  0.0000  6.0000  PL
    END-POINT  0.0625  -0.0625  0.0000  6.0000  PL
    SKEY COCP
    ITEM-CODE  10
    ITEM-DESCRIPTION  Shop Weld - .0625
    WEIGHT  0.0
PIPE
    END-POINT  0.0625  -0.0625  0.0000  6.0000  PL
    END-POINT  10.0000  -10.0000  0.0000  6.0000  PL
    ITEM-CODE  11
    ITEM-DESCRIPTION  Pipe-A53-CS-SCH40
    WEIGHT  51.0
COUPLING
    END-POINT  10.0000  -10.0000  0.0000  6.0000  PL
    END-POINT  10.0625  -10.0625  0.0000  6.0000  PL
    SKEY COCP
    ITEM-CODE  10
    ITEM-DESCRIPTION  Shop Weld - .0625
    WEIGHT  0.0
COUPLING
    END-POINT  10.0625  -10.0625  0.0000  6.0000  PL
    END-POINT  13.5625  -13.5625  0.0000  6.0000  FL
    SKEY COCP
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
MATERIALS
ITEM-CODE  9
    DESCRIPTION  Weld Neck Flange RF STD #150
ITEM-CODE  10
    DESCRIPTION  Shop Weld - .0625
ITEM-CODE  11
    DESCRIPTION  Pipe-A53-CS-SCH40
"""

# A spool with no pipe in it at all: an ell with a flange welded to each
# leg. The corner is the origin, so both faces are 12 9/16" from it.
_PIPELESS_SPOOL_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE NO-PIPE-001
    PIPING-SPEC  CS150
ELBOW
    END-POINT  0.0000  0.0000  9.0000  6.0000  PL
    END-POINT  0.0000  9.0000  0.0000  6.0000  PL
    CENTRE-POINT  0.0000  0.0000  0.0000
    SKEY ELPL
    ITEM-CODE  12
    ITEM-DESCRIPTION  Elbow 90 LR
    ANGLE  9000
    WEIGHT  24.0
COUPLING
    END-POINT  0.0000  0.0000  9.0625  6.0000  PL
    END-POINT  0.0000  0.0000  9.0000  6.0000  PL
    SKEY COCP
    ITEM-CODE  10
    ITEM-DESCRIPTION  Shop Weld - .0625
    WEIGHT  0.0
COUPLING
    END-POINT  0.0000  0.0000  9.0625  6.0000  PL
    END-POINT  0.0000  0.0000  12.5875  6.0000  FL
    SKEY COCP
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
COUPLING
    END-POINT  0.0000  9.0000  0.0000  6.0000  PL
    END-POINT  0.0000  9.0625  0.0000  6.0000  PL
    SKEY COCP
    ITEM-CODE  10
    ITEM-DESCRIPTION  Shop Weld - .0625
    WEIGHT  0.0
COUPLING
    END-POINT  0.0000  9.0625  0.0000  6.0000  PL
    END-POINT  0.0000  12.5875  0.0000  6.0000  FL
    SKEY COCP
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
"""

# One flange, nothing else: a ship-loose item with nothing to lay out.
# Two flanges on a stub of pipe, parked far away on Y so they form a second
# connected group. Appended to another file's text (no header of its own).
_LOOSE_PAIR_PCF = """FLANGE
    END-POINT  0.0000  1000.0000  0.0000  4.0000  FL
    END-POINT  0.0000  1003.5000  0.0000  4.0000  PL
    SKEY FLWN
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
PIPE
    END-POINT  0.0000  1003.5000  0.0000  4.0000  PL
    END-POINT  0.0000  1030.0000  0.0000  4.0000  PL
    ITEM-CODE  11
    ITEM-DESCRIPTION  Pipe-A53-CS-SCH40
    WEIGHT  20.0
FLANGE
    END-POINT  0.0000  1030.0000  0.0000  4.0000  PL
    END-POINT  0.0000  1033.5000  0.0000  4.0000  FL
    SKEY FLWN
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
"""

_LOOSE_FLANGE_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE LOOSE-001
    PIPING-SPEC  CS150
FLANGE
    END-POINT  0.0000  0.0000  0.0000  6.0000  FL
    END-POINT  0.0000  3.5000  0.0000  6.0000  PL
    SKEY FLWN
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
"""

# An eccentric reducer between two flanges: the faces sit on centrelines an
# inch apart, so no single straight line holds both.
_ECCENTRIC_SPOOL_PCF = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE ECC-001
    PIPING-SPEC  CS150
FLANGE
    END-POINT  20.0000  0.0000  0.0000  6.0000  FL
    END-POINT  16.5000  0.0000  0.0000  6.0000  PL
    SKEY FLWN
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  26.0
COUPLING
    END-POINT  16.5000  0.0000  0.0000  6.0000  PL
    END-POINT  16.4375  0.0000  0.0000  6.0000  PL
    SKEY COCP
    ITEM-CODE  10
    ITEM-DESCRIPTION  Shop Weld - .0625
    WEIGHT  0.0
PIPE
    END-POINT  16.4375  0.0000  0.0000  6.0000  PL
    END-POINT  4.0000  0.0000  0.0000  6.0000  PL
    ITEM-CODE  11
    ITEM-DESCRIPTION  Pipe-A53-CS-SCH40
    WEIGHT  51.0
COUPLING
    END-POINT  4.0000  0.0000  0.0000  6.0000  PL
    END-POINT  3.9375  0.0000  0.0000  6.0000  PL
    SKEY COCP
    ITEM-CODE  10
    ITEM-DESCRIPTION  Shop Weld - .0625
    WEIGHT  0.0
REDUCER-ECCENTRIC
    END-POINT  3.9375  0.0000  0.0000  6.0000  PL
    END-POINT  -2.0000  0.0000  1.0000  4.0000  PL
    FLAT-DIRECTION  DOWN
    ITEM-CODE  14
    ITEM-DESCRIPTION  Reducer Eccentric
    WEIGHT  8.0
COUPLING
    END-POINT  -2.0000  0.0000  1.0000  4.0000  PL
    END-POINT  -2.0625  0.0000  1.0000  4.0000  PL
    SKEY COCP
    ITEM-CODE  10
    ITEM-DESCRIPTION  Shop Weld - .0625
    WEIGHT  0.0
FLANGE
    END-POINT  -2.0625  0.0000  1.0000  4.0000  PL
    END-POINT  -5.5625  0.0000  1.0000  4.0000  FL
    SKEY FLWN
    ITEM-CODE  9
    ITEM-DESCRIPTION  Weld Neck Flange RF STD #150
    WEIGHT  18.0
"""


def test_notes_and_properties_render(example_doc, tmp_path):
    out = tmp_path / "notes.pdf"
    result = render_pdf(example_doc, out, RenderOptions(
        notes=["PWHT REQUIRED", "CRITICAL CHECK VALVE INSPECTION REQUIRED"],
        properties={"LINE SPEC": "CS150", "MATERIAL": "A106-B"},
        requirements=["ASME B31.1"],
    ))
    assert out.is_file() and out.stat().st_size > 1000
    assert not result.warnings


def test_project_config_carries_notes_and_properties(tmp_path):
    from pcf import ProjectConfig, init_project, load_config

    config = ProjectConfig(notes=["PWHT REQUIRED"],
                           properties={"LINE SPEC": "CS150"})
    root = init_project(tmp_path / "job", config)
    loaded = load_config(root)
    assert loaded.notes == ["PWHT REQUIRED"]
    assert loaded.properties == {"LINE SPEC": "CS150"}
    options = loaded.render_options()
    assert options.notes == ["PWHT REQUIRED"]
    assert options.properties == {"LINE SPEC": "CS150"}

    # Per-render --note / --property ADD to the standing entries; they must
    # never silently drop a standing quality note from the sheet.
    merged = loaded.render_options(notes=["FIELD WELD ONLY"],
                                   properties={"REV": "B"})
    assert merged.notes == ["PWHT REQUIRED", "FIELD WELD ONLY"]
    assert merged.properties == {"LINE SPEC": "CS150", "REV": "B"}


def test_sidecar_override_round_trip(example_doc, tmp_path):
    dims = infer_dimensions(example_doc)
    sidecar = tmp_path / "demo.dims.json"
    write_sidecar(sidecar, dims, example_doc.units_coords)

    data = json.loads(sidecar.read_text(encoding="utf-8"))
    data["dimensions"][0]["suppressed"] = True
    data["dimensions"][1]["text"] = "SEE NOTE 3"
    data["dimensions"].append({
        "kind": "manual",
        "from": [0.0, 10.0, 100.0],
        "to": [0.0, 50.0, 100.0],
        "text": None,
        "offset_mm": 10.0,
    })
    sidecar.write_text(json.dumps(data), encoding="utf-8")

    merged = merge_with_sidecar(infer_dimensions(example_doc), load_sidecar(sidecar))
    by_id = {d.id: d for d in merged}
    assert by_id[data["dimensions"][0]["id"]].suppressed is True
    assert by_id[data["dimensions"][1]["id"]].text == "SEE NOTE 3"
    manual = [d for d in merged if d.kind == "manual"]
    assert len(manual) == 1 and manual[0].offset_mm == 10.0


_ROLLING_OFFSET = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-BOLT-LENGTH INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE OFFSET-LINE
    PIPING-SPEC  CS150
PIPE
    END-POINT  -240.0000  0.0000  0.0000  6.0000  BW
    END-POINT  0.0000  0.0000  0.0000  6.0000  BW
    ITEM-CODE  1
ELBOW
    END-POINT  0.0000  0.0000  0.0000  6.0000  BW
    END-POINT  6.0000  6.0000  0.0000  6.0000  BW
    CENTRE-POINT  3.0000  0.0000  0.0000
    ITEM-CODE  2
PIPE
    END-POINT  6.0000  6.0000  0.0000  6.0000  BW
    END-POINT  30.0000  30.0000  0.0000  6.0000  BW
    ITEM-CODE  1
ELBOW
    END-POINT  30.0000  30.0000  0.0000  6.0000  BW
    END-POINT  36.0000  36.0000  0.0000  6.0000  BW
    CENTRE-POINT  33.0000  33.0000  0.0000
    ITEM-CODE  2
PIPE
    END-POINT  36.0000  36.0000  0.0000  6.0000  BW
    END-POINT  36.0000  276.0000  0.0000  6.0000  BW
    ITEM-CODE  1
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
ITEM-CODE  2
    DESCRIPTION  Elbow 45
"""


def _kinks(doc, options=None):
    """Worst page angle (degrees) between two runs collinear in the model."""
    import math

    from pcf import geometry
    from pcf.render import (Projector, _build_nts_warp, _eccentric_offset_pairs,
                            _NTS_ITERATIONS, _NTS_TINY_INCHES, _reducer_runs,
                            _skew_rigid_spans, _skew_segments,
                            _straight_runs)
    from pcf.units import coord_to_inch_factor

    options = options or RenderOptions()
    comps = [(c, pl.reference) for pl in doc.pipelines
             for c in pl.real_components()]
    pts = [p.xyz for c, _ in comps for p in c.all_points()]
    region = (8.0, 8.0, 291.0, 190.0)
    proj = Projector(options)
    proj.fit(pts, region)
    runs = _straight_runs(comps)
    if options.not_to_scale:
        tiny = _NTS_TINY_INCHES / coord_to_inch_factor(doc.units_coords)
        keep = _eccentric_offset_pairs(doc, _reducer_runs(doc))
        tol = geometry.model_tolerance(doc)
        for _ in range(_NTS_ITERATIONS):
            rigid = _skew_rigid_spans(proj, _skew_segments(runs, pts, tol, 1.0), tiny,
                                      options.nts_min_mm, options.nts_max_mm)
            proj.warp = _build_nts_warp(pts, proj.scale, options.nts_min_mm,
                                        options.nts_max_mm, tiny, keep, rigid)
            proj.fit(pts, region)

    worst = 0.0
    for i, (a0, a1) in enumerate(runs):
        for b0, b1 in runs[i + 1:]:
            da, db = geometry.sub(a1, a0), geometry.sub(b1, b0)
            la, lb = geometry.length(da), geometry.length(db)
            if la < 1e-9 or lb < 1e-9:
                continue
            ua = geometry.normalize(da)
            if abs(geometry.dot(ua, geometry.normalize(db))) < 0.9999:
                continue
            off = geometry.sub(b0, a0)
            if geometry.length(geometry.sub(
                    off, geometry.scale(ua, geometry.dot(off, ua)))) > 1e-4 * la:
                continue                       # parallel, but a different line
            pa, pa1, pb, pb1 = (proj.page(a0), proj.page(a1),
                                proj.page(b0), proj.page(b1))
            gap = math.degrees(abs(math.atan2(pa1[1] - pa[1], pa1[0] - pa[0])
                                   - math.atan2(pb1[1] - pb[1],
                                                pb1[0] - pb[0]))) % 180.0
            worst = max(worst, min(gap, 180.0 - gap))
    return worst


def test_skewed_runs_are_not_deformed_by_the_not_to_scale_warp():
    """A run off the world axes must not be bent by a per-axis warp.

    The warp remaps each axis independently. A run along an axis does not
    care -- its page direction is that projected axis whatever happens to
    lengths -- but a skewed run's direction is (sx*dx, sy*dy, sz*dz), and
    the three local slopes are unrelated. Before ``_skew_rigid_spans``, a 45
    elbow leg and the pipe welded to it, exactly collinear in the model,
    drew up to 47 degrees apart on real sheets: the fitting visibly not on
    the pipe.
    """
    from pcf import parse_document

    doc = parse_document(_ROLLING_OFFSET)
    assert _kinks(doc) == pytest.approx(0.0, abs=1e-6)
    # ...and it was never a problem without the warp, which is the proof that
    # the warp is what bends them.
    assert _kinks(doc, RenderOptions(not_to_scale=False)) == pytest.approx(
        0.0, abs=1e-6)


def test_skew_rigid_spans_leaves_an_orthogonal_sheet_alone():
    """The common case must be byte-identical to the warp before this existed."""
    from pcf import parse_document
    from pcf.render import (Projector, _skew_rigid_spans, _skew_segments,
                            _straight_runs)

    doc = parse_document(_ECCENTRIC_SPOOL)
    comps = [(c, pl.reference) for pl in doc.pipelines
             for c in pl.real_components()]
    pts = [p.xyz for c, _ in comps for p in c.all_points()]
    proj = Projector(RenderOptions())
    proj.fit(pts, (8.0, 8.0, 291.0, 190.0))
    # The reducer's own chord is skewed, but it is not a centreline the sheet
    # draws as a run -- only pipes and elbow legs are.
    assert _skew_rigid_spans(
        proj, _skew_segments(_straight_runs(comps), pts, 0.05, 1.0),
        0.3, 8.0, 70.0) is None


def test_skewed_run_still_gets_a_visible_span():
    """Direction is preserved by scaling, not by giving up on not-to-scale.

    The 8'-6" leg of the offset and the two 6" elbow arms welded to it are
    one group -- they share coordinate range on both plan axes, so the warp
    cannot scale them apart -- and the group is sized so its longest member
    reaches the readable band rather than its shortest.
    """
    import math

    from pcf import geometry, parse_document
    from pcf.render import (Projector, _build_nts_warp, _NTS_ITERATIONS,
                            _skew_rigid_spans, _skew_segments,
                            _straight_runs)

    doc = parse_document(_ROLLING_OFFSET)
    comps = [(c, pl.reference) for pl in doc.pipelines
             for c in pl.real_components()]
    pts = [p.xyz for c, _ in comps for p in c.all_points()]
    region = (8.0, 8.0, 291.0, 190.0)
    proj = Projector(RenderOptions())
    proj.fit(pts, region)
    runs = _straight_runs(comps)
    for _ in range(_NTS_ITERATIONS):
        rigid = _skew_rigid_spans(proj, _skew_segments(runs, pts, 0.05, 1.0), 0.3, 8.0, 70.0)
        proj.warp = _build_nts_warp(pts, proj.scale, 8.0, 70.0, 0.3, None, rigid)
        proj.fit(pts, region)
    assert rigid is not None

    skewed = [(a, b) for a, b in runs
              if sum(1 for k in range(3)
                     if abs(geometry.sub(b, a)[k])
                     > 1e-6) >= 2]
    assert skewed, "the fixture is meant to contain a rolling offset"
    drawn = [math.dist(proj.page(a), proj.page(b)) for a, b in skewed]
    assert max(drawn) >= 8.0        # the group reaches the readable band
    assert max(drawn) <= 70.0       # ...without overflowing it


def test_hide_weld_summary_changes_only_printed_total(example_doc, tmp_path, monkeypatch):
    from pcf.render import _Canvas

    text_calls = []
    text = _Canvas.text

    def capture(self, point, label, *args, **kwargs):
        text_calls.append(label)
        return text(self, point, label, *args, **kwargs)

    monkeypatch.setattr(_Canvas, "text", capture)
    standard = render_pdf(example_doc, tmp_path / "normal.pdf")
    standard_text = text_calls[:]
    text_calls.clear()
    hidden = render_pdf(
        example_doc, tmp_path / "hidden.pdf", RenderOptions(show_weld_summary=False)
    )
    totals = [label for label in standard_text if label.startswith("WELDS - ")]
    assert totals
    assert text_calls == [label for label in standard_text if label not in totals]
    assert hidden.welds == standard.welds
    assert hidden.bom == standard.bom
    assert hidden.callouts == standard.callouts


def test_drawing_styles_preserve_model_outputs_and_adjust_dimension_layout(example_doc, tmp_path):
    from pcf.render import _Canvas, _plan_dim_geometry

    pdf = fpdf.FPDF()
    pdf.add_page()
    standard = _Canvas(pdf)
    bold = _Canvas(pdf, line_weight_scale=1.2, dimension_font_scale=1.15,
                   dimension_style="leader")
    bold.line((0, 0), (1, 1), width=0.4)
    assert pdf.line_width == pytest.approx(0.48)
    a, b, direction = (10.0, 10.0), (100.0, 10.0), (0.0, -1.0)
    normal_dim = _plan_dim_geometry(standard, a, b, direction, 8, "2'-3")
    bold_dim = _plan_dim_geometry(bold, a, b, direction, 8, "2'-3")
    assert normal_dim["style"] == "inline"
    assert bold_dim["style"] == "leader"
    assert bold_dim["text_box"][2] > normal_dim["text_box"][2]
    short = _plan_dim_geometry(bold, a, (11.0, 10.0), direction, 8, "1")
    assert short["style"] == "outside"

    before = render_pdf(example_doc, tmp_path / "standard.pdf")
    after = render_pdf(
        example_doc, tmp_path / "styled.pdf",
        RenderOptions(line_weight_scale=1.2, dimension_font_scale=1.15,
                      dimension_style="leader"),
    )
    assert after.welds == before.welds
    assert after.bom == before.bom
    assert after.cut_pieces == before.cut_pieces
    assert after.dimensions == before.dimensions


@pytest.mark.parametrize("options", [
    {"line_weight_scale": 1.26},
    {"dimension_font_scale": float("nan")},
    {"dimension_style": "unknown"},
])
def test_invalid_style_rejects_without_rendering(example_doc, tmp_path, options):
    path = tmp_path / "invalid.pdf"
    with pytest.raises(ValueError):
        render_pdf(example_doc, path, RenderOptions(**options))
    assert not path.exists()


def test_cut_continuations_and_notes_conserve_printed_rows(example_doc, tmp_path, monkeypatch):
    import re
    from dataclasses import replace
    from pcf import render as renderer

    build = renderer.build_cutlist
    original = build(example_doc)
    cuts = [replace(original[i % len(original)], label=f"ROW{i:03}")
            for i in range(155)]
    monkeypatch.setattr(renderer, "build_cutlist", lambda doc: cuts)

    calls = []
    row_labels = []
    write = fpdf.FPDF.text

    def record(pdf, x, y, text, *args, **kwargs):
        calls.append((pdf.page_no(), text))
        if re.fullmatch(r"ROW\d{3}", text) and (pdf.page_no() > 1 or x > 300):
            row_labels.append(text)
        return write(pdf, x, y, text, *args, **kwargs)

    monkeypatch.setattr(fpdf.FPDF, "text", record)
    notes = [f"QUALITYNOTE{i:03} preserve this complete note" for i in range(100)]
    result = render_pdf(
        example_doc, tmp_path / "continuations.pdf",
        RenderOptions(drawing_no="DWG-42", revision="7", notes=notes),
    )
    assert not result.cut_truncated
    assert not any("CUT LIST truncated" in w for w in result.warnings)
    pagination = [w for w in result.warnings if w.startswith("Multi-page isometric:")]
    assert len(pagination) == 1
    assert "cut list and drawing notes continuation" in pagination[0]
    assert "weld coordinates refer to page 1" in pagination[0]
    assert "--group-cuts-by-length" in pagination[0]
    assert (1, "CUT LIST CONTINUED ON PAGE 2") in calls
    cut_pages = [page for page, text in calls if text == "CUT LIST CONTINUATION"]
    assert cut_pages and cut_pages == list(range(2, max(cut_pages) + 1))
    assert (1, f"NOTES CONTINUED ON PAGE {max(cut_pages)+1}") in calls
    assert any("DWG-42  |  REV 7  |  DRAWING ON PAGE 1" in text for _, text in calls)
    assert row_labels == [c.label for c in sorted(cuts, key=lambda c: -c.cut_length)]
    printed_notes = [int(m[1]) for _, text in calls if (m := re.search(r"QUALITYNOTE(\d{3})", text))]
    assert printed_notes == list(range(100))
    assert [(page, title) for page, title in calls if title.startswith("WELDS - ")] == [
        (1, "WELDS - FW: 1  SW: 4")
    ]


def test_long_notes_wrap_without_truncating_unbroken_identifiers(example_doc, tmp_path, monkeypatch):
    calls = []
    write = fpdf.FPDF.text

    def record(pdf, x, y, text, *args, **kwargs):
        calls.append((pdf.page_no(), text))
        return write(pdf, x, y, text, *args, **kwargs)

    monkeypatch.setattr(fpdf.FPDF, "text", record)
    identifier = "A" * 230 + "QAENDMARK"
    render_pdf(example_doc, tmp_path / "wrap.pdf", RenderOptions(notes=[identifier]))
    chunks = [(page, text) for page, text in calls if text.startswith("AAAAAAAA")]
    assert len(chunks) > 1
    assert "".join(text for _, text in chunks) == identifier
    assert all(page == 1 for page, _ in chunks)


def test_grouped_cut_rows_are_conservative_and_deterministic(example_doc):
    from dataclasses import replace
    from pcf.cutlist import BranchInfo, EndInfo, build_cutlist
    from pcf.render import _group_cut_rows

    piece = build_cutlist(example_doc)[0]
    bw, sw = EndInfo("BW", None, None, None), EndInfo("SW", None, None, None)
    base = replace(piece, item_code="6", nps='3/4"', cut_length=6.75,
                   end1_info=bw, end2_info=sw, branches=[])
    variants = [{}, {"cut_length": 6.75 - 1e-8, "end1_info": sw, "end2_info": bw},
                {"cut_length": 6.751}, {"end2_info": bw}, {"item_code": "7"},
                {"nps": '1"'}, {"item_code": None},
                {"branches": [BranchInfo("Branch", 1.0, '1"', 2.0, "UP")]},
                {"pipeline": "OTHER"}, {"description": "Different stock"}]
    cuts = [replace(base, comp_index=i, label=f"X{i}", **changes)
            for i, changes in enumerate(variants)]
    comps = [(example_doc.real_components()[0], "")] * len(cuts)
    groups, labels = _group_cut_rows(cuts, comps, example_doc.units_coords)
    assert len(groups) == len(cuts) - 1
    assert [(s.label, q) for s, q in groups if q > 1] == [("X0", 2)]
    assert labels[0] == labels[1] == "X0"
    assert cuts[1].label == "X1"
    assert sum(q for _, q in groups) == len(cuts)


def test_boxed_callout_retries_an_obscuring_local_layout(monkeypatch):
    from pcf.render import _Canvas, _boxes_overlap, _draw_callout_box

    pdf = fpdf.FPDF()
    pdf.add_page()
    canvas = _Canvas(pdf, bounds=(5, 5, 100, 100))
    canvas.label_boxes.extend([(48, 48, 6, 6), (56, 42, 10, 5)])

    def force_local_conflict(anchor, width, height, *_args, **kw):
        x, y = (51, 51)
        if kw.get("expanded"):
            return original(anchor, width, height, *_args, **kw)
        return (x, y), (x - width / 2, y - height / 2, width, height), 0.0

    original = canvas._best_placement
    monkeypatch.setattr(canvas, "_best_placement", force_local_conflict)
    anchor, _ = _draw_callout_box(canvas, (40, 51), "4", (20, 51))
    assert anchor == (40, 51)
    assert not canvas.crowded_callouts
    assert all(not _boxes_overlap(canvas.label_boxes[-1], other, 0.45)
               for other in canvas.label_boxes[:-1])


def test_boxed_callout_never_silently_hides_unplaceable_content(example_doc, tmp_path, monkeypatch):
    from pcf import render as renderer

    draw = renderer._draw_callouts

    def cover_drawing(canvas, *args, **kwargs):
        canvas.label_boxes.append(canvas.bounds)
        return draw(canvas, *args, **kwargs)

    monkeypatch.setattr(renderer, "_draw_callouts", cover_drawing)
    result = render_pdf(example_doc, tmp_path / "crowded.pdf")
    assert result.callouts
    assert any("boxed callout(s) could not avoid adjacent marks" in w for w in result.warnings)


@pytest.mark.parametrize("quadrant", ["NE", "SW"])
@pytest.mark.parametrize("joint", ["SW", "BW"])
def test_olet_socket_plane_gap_and_registered_welds(tmp_path, monkeypatch, quadrant, joint):
    import math
    from pcf import load
    from pcf import render as renderer

    source = tmp_path / "sockolet.pcf"
    source.write_text(f"""UNITS-BORE INCH
UNITS-CO-ORDS INCH
PIPELINE-REFERENCE MAIN
PIPE
    END-POINT 0 0 0 2 BW
    END-POINT 0 0 40 2 BW
    ITEM-CODE 1
SOCKOLET
    CENTRE-POINT 0 0 20
    BRANCH1-POINT 2 0 20 0.75 {joint}
    SKEY SK{joint}
    ITEM-CODE 2
WELD
    END-POINT 2 0 20 0.75 {joint}
    END-POINT 2 0 20 0.75 {joint}
    SKEY WW{joint}
PIPE
    END-POINT 2 0 20 0.75 {joint}
    END-POINT 9 0 20 0.75 BW
    ITEM-CODE 3
PIPELINE-REFERENCE OTHER
WELD
    END-POINT 2 0 20 0.75 SW
    END-POINT 2 0 20 0.75 SW
    SKEY WWSW
PIPE
    END-POINT 2 0 20 0.75 SW
    END-POINT 2 10 20 0.75 BW
    ITEM-CODE 4
""")
    doc = load(source)
    calls = {}
    draw = renderer._draw_weld_symbol

    def record(canvas, proj, weld, dot, **kwargs):
        calls[weld.pipeline, weld.joint] = (dot, kwargs["outlet_axes"], proj.page(weld.xyz))
        return draw(canvas, proj, weld, dot, **kwargs)

    monkeypatch.setattr(renderer, "_draw_weld_symbol", record)
    def render(nts):
        calls.clear()
        result = render_pdf(doc, tmp_path / f"olet-{nts}.pdf",
                            RenderOptions(not_to_scale=nts, quadrant=quadrant))
        socket, axes, projected = calls["MAIN", joint]
        other, other_axes, other_projected = calls["OTHER", "SW"]
        assert other_axes is None and other == other_projected
        out, across = axes
        # Vertical header means the olet face and socket spine are vertical.
        assert across[0] == pytest.approx(0)
        assert abs(across[1]) == pytest.approx(1)
        assert out[0] != 0
        face = next(c for c in result.callouts if c.item == "2")
        pipe_weld = next(w for w in result.welds if w.pipeline == "MAIN" and w.joint == joint)
        assert (pipe_weld.x_mm, pipe_weld.y_mm) == tuple(round(v, 2) for v in socket)
        assert (pipe_weld.world_x, pipe_weld.world_y, pipe_weld.world_z) == (2, 0, 20)
        gap = math.dist((face.anchor_x_mm, face.anchor_y_mm), socket)
        assert gap < .01 if nts else gap > .1
        assert math.dist(socket, projected) > .1 if nts else socket == projected
        return result

    nts, scaled = render(True), render(False)
    assert [(w.world_x, w.world_y, w.world_z, w.joint, w.pipeline) for w in nts.welds] == [
        (w.world_x, w.world_y, w.world_z, w.joint, w.pipeline) for w in scaled.welds]
    assert nts.bom == scaled.bom
    assert nts.cut_pieces == scaled.cut_pieces
