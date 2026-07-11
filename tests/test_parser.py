"""Parser, model, and writer behaviour."""

from pcf import parse_document, write_document


def test_round_trip_byte_identical(example_path):
    text = example_path.read_text(encoding="utf-8")
    doc = parse_document(text)
    assert write_document(doc) == text


def test_structure(example_doc):
    assert example_doc.units_coords == "INCH"
    assert example_doc.units_bore == "INCH"
    assert [p.reference for p in example_doc.pipelines] == ["DEMO-LINE-001"]
    comps = example_doc.real_components()
    types = [c.type for c in comps]
    assert types.count("PIPE") == 2
    assert types.count("COUPLING") == 4
    assert "TEE-SET-ON" in types and "CAP" in types


def test_points_and_attributes(example_doc):
    flange = example_doc.real_components()[0]
    assert flange.type == "FLANGE"
    assert flange.skey == "FLWN"
    eps = flange.end_points
    assert len(eps) == 2
    assert eps[0].connection_type == "FL"
    assert eps[0].bore == 4.0
    assert flange.item_code == "1"
    assert flange.weight == 17.0


def test_materials_section(example_doc):
    materials = example_doc.materials_descriptions()
    assert materials["3"] == "Pipe-A53-CS-SCH40"
    assert len(materials) == 7


def test_component_edit_preserves_other_lines(example_doc):
    pipe = next(c for c in example_doc.real_components() if c.type == "PIPE")
    before = [a.raw for a in pipe.attributes if a.key != "ITEM-CODE"]
    pipe.set("ITEM-CODE", "99")
    after = [a.raw for a in pipe.attributes if a.key != "ITEM-CODE"]
    assert before == after
    assert pipe.item_code == "99"


def test_blank_and_unknown_lines_survive():
    text = (
        "ISOGEN-FILES ISOGEN.FLS\r\n"
        "UNITS-BORE INCH\r\n"
        "UNITS-CO-ORDS INCH\r\n"
        "PIPELINE-REFERENCE X-1\r\n"
        "    UNKNOWN-FUTURE-ATTRIBUTE  some value\r\n"
        "SOME-NEW-COMPONENT-TYPE\r\n"
        "    END-POINT  0 0 0 2.0\r\n"
        "\r\n"
        "    WEIRD-KEY  data\r\n"
    )
    doc = parse_document(text)
    assert write_document(doc) == text
    comp = doc.pipelines[0].components[0]
    assert comp.type == "SOME-NEW-COMPONENT-TYPE"
    assert comp.get("WEIRD-KEY") == "data"
