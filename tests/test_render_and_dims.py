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
