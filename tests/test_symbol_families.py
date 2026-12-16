"""Catalog semantics and symbol dispatch, not a CAD glyph-conformance claim."""
import csv
from pathlib import Path
import subprocess
import sys

import pytest

from pcf import RenderOptions, derive_welds, parse_document, render, render_pdf
from pcf.skeys import filter_symbol, is_weld_coupling, valve_operator, valve_subtype

fpdf = pytest.importorskip("fpdf")
ROOT = Path(__file__).resolve().parents[1]
HEADER = ("ISOGEN-FILES ISOGEN.FLS\nUNITS-BORE INCH\nUNITS-CO-ORDS INCH\n"
          "PIPELINE-REFERENCE SYMBOLS\n")


@pytest.mark.parametrize("key,desc,family", [
    ("VTSC", "butterfly valve", "GATE"), ("VGFL", None, "GLOBE"),
    ("VYSW", None, "BUTTERFLY"), ("VRBW", None, "RELIEF"),
    ("VBSC", None, "BALL"), ("VCSC", "Ball Check Valve", "CHECK"),
    ("CKSC", "Ball Check Valve", "CHECK"), ("VVBW", "Ball Check Valve", "CHECK"),
    (None, "Ball Check Valve", "CHECK"), ("VG_CUSTOM", None, "BASIC"),
    ("VT99", None, "BASIC"), ("VNFL", None, "NEEDLE"), ("VDPL", None, "DIAPHRAGM"),
    ("VXFL", None, "PRESSURE_REDUCING"), ("AXSC", None, "PRESSURE_REDUCING"),
    ("VKFL", None, "COCK"), ("VSFL", None, "SLIDE"), ("VPBW", None, "PLUG"),
    ("ZZBW", "instrument PRV", "BASIC"),
])
def test_catalog_valve_families(key, desc, family):
    assert valve_subtype(desc, key) == family


@pytest.mark.parametrize("key,expected", [
    ("CVSC", "CONTROL"), ("MVFL", "MOTOR"), ("HAFL", "HAND"), ("S3FL", "SQUARE"),
])
def test_catalog_control_indicators_render_as_valves_not_instrument_boxes(
        tmp_path, monkeypatch, key, expected):
    assert valve_operator(None, key) == expected
    pc = parse_document(HEADER + "INSTRUMENT\n    END-POINT 0 0 0 4 FL\n"
                        "    END-POINT 10 0 0 4 FL\n    CENTRE-POINT 5 0 0\n"
                        f"    SKEY {key}\n    ITEM-CODE 1\n")
    captured = []
    actual = render._draw_valve

    def tracked(*args):
        captured.append(args[4].skey)
        actual(*args)

    monkeypatch.setattr(render, "_draw_valve", tracked)
    result = render_pdf(pc, tmp_path / "control.pdf")
    assert captured == [key]
    assert result.bom[0].cls == "INSTRUMENT"  # drafting fix, no material reclassification
    assert not result.warnings


@pytest.mark.parametrize("kind,key,desc,expected", [
    ("TRAP", "TISC", None, ("TRAP", "INLINE")),
    ("TRAP-ANGLE", "TASC", None, ("TRAP", "ANGLE")),
    ("FILTER", "FISC", None, ("FILTER", "INLINE")),
    ("FILTER", "FISC", "Y-strainer, forged", ("FILTER", "Y")),
    ("FILTER", "FYSC", None, ("FILTER", "Y")),
    ("FILTER", "FOFL", "Y-strainer", ("FILTER", "OFFSET")),
    ("FILTER-RETURN", "FXFL", None, ("FILTER", "RETURN")),
])
def test_filter_catalog_and_descriptions(kind, key, desc, expected):
    assert filter_symbol(kind, desc, key) == expected


def test_filter_and_trap_have_distinct_rendered_paths_and_material_fallback(tmp_path, monkeypatch):
    pc = parse_document(
        HEADER + "TRAP\n    END-POINT 0 0 0 4 SC\n    END-POINT 8 0 0 4 SC\n"
        "    SKEY TISC\n    ITEM-CODE 1\n"
        "FILTER\n    END-POINT 8 0 0 4 SC\n    END-POINT 16 0 0 4 SC\n"
        "    SKEY FISC\n    ITEM-CODE 2\n"
        "FILTER\n    END-POINT 16 0 0 4 SC\n    END-POINT 24 0 0 4 SC\n"
        "    SKEY FISC\n    ITEM-CODE 3\n"
        "MATERIALS\nITEM-CODE 1\n    DESCRIPTION Steam trap\n"
        "ITEM-CODE 2\n    DESCRIPTION Y-strainer\n"
        "ITEM-CODE 3\n    DESCRIPTION Basket strainer\n")
    calls = []
    actual = render._draw_inline_filter

    def tracked(canvas, proj, ends, centers, family, shape):
        start = len(canvas.segments)
        out = actual(canvas, proj, ends, centers, family, shape)
        calls.append((family, shape, len(canvas.segments) - start))
        return out

    monkeypatch.setattr(render, "_draw_inline_filter", tracked)
    result = render_pdf(pc, tmp_path / "traps-filters.pdf", RenderOptions(show_dimensions=False))
    assert [entry[:2] for entry in calls] == [
        ("TRAP", "INLINE"), ("FILTER", "Y"), ("FILTER", "INLINE")]
    assert len({entry[2] for entry in calls}) == 3
    assert len(result.bom) == 3
    assert not result.warnings


@pytest.mark.parametrize("quad", ["NE", "NW", "SE", "SW"])
def test_blind_key_keeps_the_t_and_parallel_double_face(quad):
    pc = parse_document(
        HEADER + "FLANGE\n    END-POINT 0 0 0 4 BW\n    END-POINT 8 0 0 4 FL\n"
        "    SKEY FLBL\n")
    comp = pc.real_components()[0]
    proj = render.Projector(RenderOptions(quadrant=quad))
    faces, planes, ports = render._assembly_planes(pc, proj)
    pdf = fpdf.FPDF(unit="mm")
    pdf.add_page()
    canvas = render._Canvas(pdf)
    render._draw_component(canvas, proj, comp, pc, faces, planes=planes, flanged_ports=ports)
    stem, face, seal = canvas.segments
    assert stem[1] == pytest.approx(render._v2_mid(*face))
    assert render._v2_sub(*face) == pytest.approx(render._v2_sub(*seal))


@pytest.mark.parametrize("key,category,label,note", [
    ("WW", "FABRICATION", "SW", ""), ("WS", None, "FW", ""),
    ("WF", None, "FFW", ""), ("WSCP", None, "FW", ""),
    ("WWBW", None, "SW", ""), ("WOF", None, "FFW", "Offshore Weld"),
    ("ZZ", "ERECTION", "FW", ""),
])
def test_weld_category_is_separate_from_joint(key, category, label, note):
    pc = parse_document(
        HEADER + "WELD\n    END-POINT 0 0 0 4 BW\n"
        f"    END-POINT 0 0 0 4 BW\n    SKEY {key}\n"
        + (f"    CATEGORY {category}\n" if category else ""))
    weld = derive_welds(pc)[0]
    assert (weld.label, weld.joint, weld.notes, weld.xyz) == (label, "BW", note, (0, 0, 0))


@pytest.mark.parametrize("ambiguous", [False, True])
def test_socket_requires_a_unique_inserted_pipe_even_on_zero_length_weld(ambiguous):
    second = "PIPE" if ambiguous else "VALVE"
    pc = parse_document(
        HEADER + "PIPE\n    END-POINT -10 0 0 4 PL\n    END-POINT 0 0 0 4 PL\n"
        "WELD\n    END-POINT 0 0 0 4 SW\n    END-POINT 0 0 0 4 SW\n    SKEY WS\n"
        f"{second}\n    END-POINT 0 0 0 4 SW\n    END-POINT 10 0 0 4 SW\n")
    weld = derive_welds(pc)[0]
    assert weld.joint == "SW" and weld.label == "FW"
    assert weld.insert_toward == (None if ambiguous else (-10, 0, 0))


def test_cli_preserves_real_coupling_and_weld_sidecar(tmp_path):
    assert not is_weld_coupling("COUPLING", "Socket Weld Coupling", "COSW")
    assert not is_weld_coupling("UNION", "Butt Weld Union", "UNBW")
    source = tmp_path / "verified.pcf"
    source.write_text(
        HEADER + "PIPE\n    END-POINT 0 0 0 4 BW\n"
        "    END-POINT 10 0 0 4 BW\n    ITEM-CODE 1\n"
        "WELD\n    END-POINT 10 0 0 4 BW\n    END-POINT 10 0 0 4 BW\n"
        "    SKEY WS\n    ITEM-CODE 9001\n"
        "COUPLING\n    END-POINT 10 0 0 4 SW\n    END-POINT 10.2 0 0 4 SW\n"
        "    SKEY COSW\n    ITEM-CODE 22\n    ITEM-DESCRIPTION Socket Weld Coupling\n"
        "PIPE\n    END-POINT 10.2 0 0 4 BW\n    END-POINT 20 0 0 4 BW\n    ITEM-CODE 1\n")
    run = subprocess.run([sys.executable, str(ROOT / "scripts/render_iso.py"), str(source),
                          "--out-dir", str(tmp_path)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    with (tmp_path / "verified_bom.csv").open() as fp:
        bom = list(csv.DictReader(fp))
    assert {row["item"] for row in bom} == {"1", "22"}
    with (tmp_path / "verified_welds.csv").open() as fp:
        welds = list(csv.DictReader(fp))
    assert len(welds) == 1 and (welds[0]["label"], welds[0]["joint"]) == ("FW", "BW")
    preview = render_pdf(parse_document(source.read_text()), tmp_path / "preview.pdf")
    assert "9001" not in {c.item for c in preview.callouts}
