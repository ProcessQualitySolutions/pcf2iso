"""Drawing-only regressions: projection, leader ink and dimension chains."""
import math
from pathlib import Path

import pytest

from pcf import RenderOptions, load, parse_document, render_pdf
from pcf.render import (
    Projector, _Canvas, _assembly_planes, _draw_component, _plan_best_dim,
    _seg_hits_box, _segs_cross, _v2_mid,
)

fpdf = pytest.importorskip("fpdf")


def panel(run):
    def end(t, code=""):
        coords = " ".join(str(t * value) for value in run)
        return f"    END-POINT {coords} 4 {code}\n"

    return parse_document(
        "ISOGEN-FILES ISOGEN.FLS\nUNITS-BORE INCH\nUNITS-CO-ORDS INCH\n"
        "PIPELINE-REFERENCE V\n"
        "FLANGE\n" + end(0, "BW") + end(3, "FL") +
        "GASKET\n" + end(3) + end(3.125) +
        "VALVE\n" + end(12) + end(3.125) +
        "FLANGE\n" + end(15, "BW") + end(12, "FL") +
        "MATERIALS\n"
    )


def canvas():
    pdf = fpdf.FPDF(unit="mm")
    pdf.add_page()
    return _Canvas(pdf)


@pytest.mark.parametrize("quad", ["NE", "NW", "SE", "SW"])
@pytest.mark.parametrize("run", [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, .25, .45)])
def test_same_projection_for_flange_gasket_and_both_valve_faces(run, quad):
    doc = panel(run)
    proj = Projector(RenderOptions(quadrant=quad))
    proj.set_skew(10)
    proj.scale = 3.0
    faces, planes, ports = _assembly_planes(doc, proj)
    comps = doc.real_components()
    assert {planes[id(c)] for c in comps} == {planes[id(comps[0])]}
    assert ports == {(id(comps[2]), 0), (id(comps[2]), 1)}
    ink = []
    for comp in comps:
        c = canvas()
        _draw_component(c, proj, comp, doc, faces, planes=planes, flanged_ports=ports)
        ink.append(c.segments)
    assert [len(v) for v in ink] == [2, 1, 6, 2]  # two T's, a gasket and a bow tie
    cross = planes[id(comps[0])]
    for a, b in (ink[0][1], ink[1][0], ink[2][2], ink[2][5], ink[3][1]):
        assert math.dist(a, b) > 1
        assert abs((b[0]-a[0])*cross[1] - (b[1]-a[1])*cross[0]) < 1e-8
    for index in (0, 3):
        assert ink[index][0][1] == pytest.approx(_v2_mid(*ink[index][1]))
    assert math.dist(_v2_mid(*ink[2][2]), _v2_mid(*ink[3][1])) == pytest.approx(1.1)


def test_valve_at_weld_end_is_not_a_bolted_contact():
    doc = parse_document(
        "ISOGEN-FILES ISOGEN.FLS\nUNITS-BORE INCH\nUNITS-CO-ORDS INCH\n"
        "PIPELINE-REFERENCE V\nFLANGE\n    END-POINT 0 0 0 4 BW\n"
        "    END-POINT 3 0 0 4 FL\nVALVE\n    END-POINT 0 0 0 4 BW\n"
        "    END-POINT -9 0 0 4 BW\nMATERIALS\n")
    assert not _assembly_planes(doc, Projector(RenderOptions()))[2]


@pytest.mark.parametrize("obstacle", ["text", "weld", "line"])
def test_leader_avoids_obstacle_even_if_box_would_be_clear(obstacle):
    c = _Canvas(None)
    a, b = (50, 50), (20, 50)
    box = (54, 49, 2, 2)
    line = ((55, 48), (55, 52))
    if obstacle == "line":
        c.segments.append(line)
    else:
        (c.weld_boxes if obstacle == "weld" else c.label_boxes).append(box)
    pos = c.place_label(a, 2, 2, b, min_leader=12, avoid_geometry=True)
    assert not _seg_hits_box(a, pos, box)
    assert not _segs_cross(a, pos, *line)


def test_auto_lane_and_explicit_offsets():
    c = canvas()
    proj = Projector(RenderOptions())
    proj.offset = (60, 60)
    def plan(offset, auto):
        return _plan_best_dim(c, proj, (0, 0, 0), (65, 0, 0),
                              "65", offset, [0], (100, 100), auto=auto)[0]
    # Block the text positions on every 9 mm lane.
    from pcf.render import _axis_screen_dirs
    a, b = proj.page((0, 0, 0)), proj.page((65, 0, 0))
    x, y = _v2_mid(a, b)
    for dx, dy in _axis_screen_dirs(proj)[1:]:
        for sign in (1, -1):
            c.label_boxes.append((x + dx*9*sign - .4, y + dy*9*sign - .4, .8, .8))
    assert plan(6, True)["track"][3] != 9
    for offset, auto in [(0, True), (6, False), (12, True)]:
        assert plan(offset, auto)["track"][3] == offset


def test_connected_dimension_chain_and_repeated_render(tmp_path, monkeypatch):
    from pcf import render
    doc = load(Path(__file__).parents[1] / "examples" / "flanged_valve.pcf")
    old = render._render_dim
    tracks = []
    def collect(c, g):
        tracks.append(g["track"])
        old(c, g)
    monkeypatch.setattr(render, "_render_dim", collect)
    first = render_pdf(doc, tmp_path / "first.pdf")
    assert not first.warnings
    assert len(tracks) == 8
    vertical = [(direct, lane) for a, b, direct, lane in tracks if abs(a[0]-b[0]) < 1e-5]
    assert len(vertical) == 4 and len(set(vertical)) == 1
    again = render_pdf(doc, tmp_path / "second.pdf")
    assert first.callouts == again.callouts
    assert tracks[:8] == tracks[8:]
