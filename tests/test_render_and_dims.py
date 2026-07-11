"""Rendering, weld position capture, and dimension inference/override."""

import json

import pytest

from pcf import (
    RenderOptions,
    infer_dimensions,
    load_sidecar,
    merge_with_sidecar,
    render_pdf,
    write_sidecar,
)

fpdf = pytest.importorskip("fpdf")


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
