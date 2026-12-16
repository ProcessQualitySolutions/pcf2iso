"""Schematic fitting visibility without changing fabrication measurements."""
import math
from pathlib import Path
import sys
import subprocess

import pytest

from pcf import RenderOptions, load, parse_document, render_pdf
from pcf import render

ROOT = Path(__file__).parents[1]
FIXTURE = ROOT / "examples" / "long-run-valve.pcf"
pytest.importorskip("fpdf")


def measure_valves(monkeypatch):
    widths = []
    original = render._draw_valve

    def measure(canvas, proj, ends, mid, comp, *extra):
        widths.append(math.dist(*ends[:2]))
        return original(canvas, proj, ends, mid, comp, *extra)

    monkeypatch.setattr(render, "_draw_valve", measure)
    return widths


@pytest.mark.parametrize("quadrant", ["NE", "NW"])
def test_200_ft_before_valve_fits_schematic_but_not_true_scale(tmp_path, monkeypatch, quadrant):
    doc = load(FIXTURE)
    widths = measure_valves(monkeypatch)
    original = render_pdf(doc, tmp_path / "to-scale.pdf",
                          RenderOptions(not_to_scale=False, quadrant=quadrant))
    schematic = render_pdf(doc, tmp_path / "schematic.pdf",
                           RenderOptions(quadrant=quadrant))
    assert widths[0] < 1.1 and widths[1] >= 8.0
    assert not schematic.warnings
    assert original.bom == schematic.bom
    assert original.cut_pieces == schematic.cut_pieces
    assert original.dimensions == schematic.dimensions
    assert len(schematic.welds) == len(original.welds) == 1
    assert (schematic.welds[0].world_x, original.welds[0].world_x) == (2400, 2400)
    assert "200'-0\"" in {v.cut_length_text(doc.units_coords) for v in schematic.cut_pieces}
    assert (original.welds[0].x_mm, original.welds[0].y_mm) != (
        schematic.welds[0].x_mm, schematic.welds[0].y_mm)


def test_bounded_retry_prefers_valve_over_pipe_spacing(tmp_path, monkeypatch):
    source = FIXTURE.read_text()
    # Tight dimension/coordinate stations deliberately consume the page.
    pipes = "".join(
        f"PIPE\n    END-POINT {2420+i*4} 0 0 4 BW\n"
        f"    END-POINT {2420+(i+1)*4} 0 0 4 BW\n    ITEM-CODE 1\n"
        for i in range(95))
    doc = parse_document(source.replace("MATERIALS\n", pipes + "MATERIALS\n"))
    widths = measure_valves(monkeypatch)
    trials = render._NTS_FITTING_TRIALS
    opts = RenderOptions(show_bom=False, show_dimensions=False, paper="letter")
    monkeypatch.setattr(render, "_NTS_FITTING_TRIALS", ())
    old = render_pdf(doc, tmp_path / "default-only.pdf", opts)
    monkeypatch.setattr(render, "_NTS_FITTING_TRIALS", trials)
    after = render_pdf(doc, tmp_path / "fitting-first.pdf", opts)
    assert widths[0] < 7.75 < widths[1]
    assert any("below page readability target" in w for w in old.warnings)
    assert not after.warnings
    assert old.cut_pieces == after.cut_pieces


def test_rolled_incompatible_scaling_warns_and_true_scale_does_not(tmp_path, monkeypatch):
    source = FIXTURE.read_text()
    # A different parallel run overlaps the valve range on every axis.
    # Their shared-slope constraint cannot enlarge the tiny body without
    # magnifying this whole long run, so call for review rather than kink it.
    def endpoint(line):
        if "END-POINT " in line or "CENTRE-POINT " in line:
            parts = line.split()
            x = float(parts[1])
            parts[2], parts[3] = str(x*.25), str(x*.45)
            return "    " + " ".join(parts)
        return line

    source = "\n".join(map(endpoint, source.splitlines())) + "\n"
    source = source.replace(
        "MATERIALS\n", "PIPE\n    END-POINT 0 0 200 4 BW\n"
        "    END-POINT 2500 625 1325 4 BW\n    ITEM-CODE 1\nMATERIALS\n")
    doc = parse_document(source)
    printed = []
    stamp = render._draw_nts_stamp

    def review(c, region, **kw):
        printed.append(kw.get("review", False))
        return stamp(c, region, **kw)
    monkeypatch.setattr(render, "_draw_nts_stamp", review)
    opts = RenderOptions(show_bom=False, show_dimensions=False)
    nts = render_pdf(doc, tmp_path / "small.pdf", opts)
    assert printed == [True]
    assert any("BOM item(s): 2" in w and "split the sheet" in w for w in nts.warnings)
    opts.not_to_scale = False
    scale = render_pdf(doc, tmp_path / "true.pdf", opts)
    assert printed == [True] and not scale.warnings


@pytest.mark.parametrize("minimum,maximum", [(0, 70), (8, 4), (8, math.inf), (math.nan, 70)])
def test_invalid_schematic_bounds_do_not_write_pdf(tmp_path, minimum, maximum):
    out = tmp_path / "invalid.pdf"
    with pytest.raises(ValueError, match="finite"):
        render_pdf(load(FIXTURE), out, RenderOptions(nts_min_mm=minimum, nts_max_mm=maximum))
    assert not out.exists()
    assert render_pdf(load(FIXTURE), out, RenderOptions(not_to_scale=False,
                      nts_min_mm=minimum, nts_max_mm=maximum)).pdf_path == out


def test_cli_returns_clean_error_for_bad_warp_bounds(tmp_path):
    run = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_iso.py"), str(FIXTURE),
         "--nts-min-mm", "nan", "--out-dir", str(tmp_path)],
        capture_output=True, text=True)
    assert run.returncode == 2
    assert "0 < nts-min-mm <= nts-max-mm" in run.stderr
    assert "Traceback" not in run.stderr
    assert not list(tmp_path.glob("*.pdf"))
