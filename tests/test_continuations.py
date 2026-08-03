"""Continuation callouts: which drawing the piping runs onto."""

import pytest

from pcf import (
    RenderOptions,
    build_continuation_map,
    load,
    parse_document,
    render_pdf,
)

fpdf = pytest.importorskip("fpdf")


def test_continuation_names_the_next_drawing_not_the_spool(split_paths):
    """The callout has to print the *sheet* name, which the PCF never knows.

    The file's own reference names the neighbouring pipeline or spool, and a
    sheet is not a spool: a distance split routinely puts several spools on
    one drawing. So the name is resolved across the set of documents being
    rendered together -- here two halves of one line, whose cut ends meet.
    """
    lower, upper = split_paths
    sheets = [("JOB-SHEET-1", load(lower)), ("JOB-SHEET-2", load(upper))]
    found = build_continuation_map(sheets)

    assert [c.drawing for c in found["JOB-SHEET-1"]] == ["JOB-SHEET-2"]
    assert [c.drawing for c in found["JOB-SHEET-2"]] == ["JOB-SHEET-1"]
    # ... and both name the same joint, from the two sides of it.
    assert found["JOB-SHEET-1"][0].point == found["JOB-SHEET-2"][0].point
    # Nothing in the callout comes from the file's own naming.
    for cont in found["JOB-SHEET-1"]:
        assert cont.resolved
        assert "DEMO-LINE" not in cont.label and "DEMO-SPOOL" not in cont.label


def test_rendering_one_sheet_alone_resolves_nothing(split_paths):
    """A sheet cannot know its neighbours; the render set is what knows."""
    lower, _upper = split_paths
    found = build_continuation_map([("JOB-SHEET-1", load(lower))])
    assert found["JOB-SHEET-1"] == []


_STOPS_HERE = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE CONT-LINE-001
    PIPING-SPEC  CS150
END-POSITION-OPEN
    CO-ORDS 0.0000 0.0000 0.0000
END-CONNECTION-PIPELINE
    CO-ORDS 0.0000 36.0000 0.0000
    PIPELINE-REFERENCE  CONT-LINE-002
PIPE
    END-POINT  0.0000  0.0000  0.0000  4.0000  PL
    END-POINT  0.0000  36.0000  0.0000  4.0000  PL
    ITEM-CODE  1
    ITEM-DESCRIPTION  Pipe-A53-CS-SCH40
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
"""


def test_a_declared_line_end_gets_no_continuation():
    """END-POSITION-OPEN is the file saying the line stops there."""
    doc = parse_document(_STOPS_HERE)
    found = build_continuation_map([("SHEET", doc)])["SHEET"]
    assert [c.point for c in found] == [(0.0, 36.0, 0.0)]


def test_unresolved_continuation_falls_back_to_the_pcf_reference(tmp_path):
    """Piping that continues past everything being rendered still gets a mark.

    The file's own reference is the only name available then, so it is used
    -- and the render says so, because it is the neighbouring *line*, not the
    neighbouring drawing, and nobody should read it as a sheet number.
    """
    doc = parse_document(_STOPS_HERE)
    found = build_continuation_map([("SHEET", doc)])["SHEET"]
    assert len(found) == 1
    assert not found[0].resolved
    assert found[0].label == "CONT-LINE-002"

    result = render_pdf(doc, tmp_path / "cont.pdf",
                        RenderOptions(continuations=found))
    assert len(result.continuations) == 1
    assert any("CONT-LINE-002" in w for w in result.warnings)


_WELDED_THROUGH = """ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE CONT-LINE-001
    PIPING-SPEC  CS150
END-POSITION-OPEN
    CO-ORDS 0.0000 0.0000 0.0000
END-CONNECTION-PIPELINE
    CO-ORDS 0.0000 36.0000 0.0000
    PIPELINE-REFERENCE  CONT-LINE-002
PIPE
    END-POINT  0.0000  0.0000  0.0000  4.0000  PL
    END-POINT  0.0000  36.0000  0.0000  4.0000  PL
    ITEM-CODE  1
PIPELINE-REFERENCE CONT-LINE-002
    PIPING-SPEC  CS150
END-CONNECTION-PIPELINE
    CO-ORDS 0.0000 36.0000 0.0000
    PIPELINE-REFERENCE  CONT-LINE-001
END-POSITION-OPEN
    CO-ORDS 0.0000 72.0000 0.0000
PIPE
    END-POINT  0.0000  36.0000  0.0000  4.0000  PL
    END-POINT  0.0000  72.0000  0.0000  4.0000  PL
    ITEM-CODE  1
MATERIALS
ITEM-CODE  1
    DESCRIPTION  Pipe-A53-CS-SCH40
"""


def test_a_junction_that_stays_on_the_sheet_is_not_a_continuation():
    """Two pipelines welded together on one drawing continue nowhere.

    Both declare each other with END-CONNECTION-PIPELINE records, which is
    exactly what a real export does -- and taking those records as exits put
    a "continues on..." callout in the middle of an unbroken run.
    """
    doc = parse_document(_WELDED_THROUGH)
    assert build_continuation_map([("SHEET", doc)])["SHEET"] == []


def test_continuation_marks_carry_the_joint_coordinates(split_paths, tmp_path):
    """The block prints plant N/E/EL for the hand-off, so the two sheets can
    be tied together in the field without hunting for the matching end."""
    from pcf.render import _coordinate_lines

    lower, upper = split_paths
    docs = {"SHEET-1": load(lower), "SHEET-2": load(upper)}
    found = build_continuation_map(list(docs.items()))

    options = RenderOptions(continuations=found["SHEET-1"])
    result = render_pdf(docs["SHEET-1"], tmp_path / "one.pdf", options)
    assert len(result.continuations) == 1

    lines = _coordinate_lines(result.continuations[0].point,
                              docs["SHEET-1"], options)
    # Default north_axis Y: model +Y is north, +X east, +Z elevation.
    point = result.continuations[0].point
    assert lines[0].startswith("N ") and " E " in lines[0]
    assert lines[1].startswith("EL ")
    assert f"{int(point[2]) // 12}'" in lines[1]
