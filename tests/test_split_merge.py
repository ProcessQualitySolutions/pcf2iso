"""Splitting and merging documents."""

import pytest

from pcf import MergeError, derive_welds, load, merge_documents, split_document
from pcf.parser import write_document


def test_split_at_weld(example_doc):
    welds = derive_welds(example_doc)
    weld3 = next(w for w in welds if w.number == 3)
    result = split_document(example_doc, [weld3.xyz])
    assert len(result.parts) == 2
    total = sum(len(p.real_components()) for p in result.parts)
    assert total == len(example_doc.real_components())
    # every part keeps the header and materials
    for part in result.parts:
        assert part.units_coords == "INCH"
        assert part.materials_lines[0].strip() == "MATERIALS"


def test_split_does_not_mutate_source(example_doc):
    before = write_document(example_doc)
    welds = derive_welds(example_doc)
    split_document(example_doc, [welds[0].xyz])
    assert write_document(example_doc) == before


def test_split_mid_pipe(example_doc):
    # a point halfway along the north run, away from any joint
    result = split_document(example_doc, [(0.0, 30.0, 100.0)])
    assert len(result.parts) == 2
    assert any("cut PIPE" in note for note in result.notes)
    # the cut pipe produced one extra component
    total = sum(len(p.real_components()) for p in result.parts)
    assert total == len(example_doc.real_components()) + 1


def test_merge_rejoins_split(split_paths):
    a, b = (load(p) for p in split_paths)
    result = merge_documents([a, b])
    assert not any("NOT ADJACENT" in w for w in result.warnings)
    merged = result.document
    assert len(merged.real_components()) == \
        len(a.real_components()) + len(b.real_components())


def test_merge_warns_when_not_adjacent(example_doc, split_paths):
    far = load(split_paths[0])
    # push the second model a mile away
    for comp in far.all_components():
        for attr in comp.attributes:
            if attr.key == "END-POINT":
                tokens = attr.raw.split()
                tokens[1] = str(float(tokens[1]) + 50000.0)
                attr.raw = "    " + "  ".join(tokens)
    result = merge_documents([example_doc, far])
    assert any("NOT ADJACENT" in w for w in result.warnings)


def test_merge_reconciles_item_codes(example_doc, split_paths):
    other = load(split_paths[0])
    # give code 3 a different meaning in the incoming file
    for comp in other.all_components():
        if comp.item_code == "3":
            comp.set("ITEM-DESCRIPTION", "Pipe-A106B-SCH80")
    lines = []
    for raw in other.materials_lines:
        if raw.strip().startswith("DESCRIPTION") and "Pipe-A53" in raw:
            raw = raw.replace("Pipe-A53-CS-SCH40", "Pipe-A106B-SCH80")
        lines.append(raw)
    other.materials_lines = lines
    result = merge_documents([example_doc, other])
    assert result.item_code_remaps
    remap = next(iter(result.item_code_remaps.values()))
    assert "3" in remap
    materials = result.document.materials_descriptions()
    assert materials["3"] == "Pipe-A53-CS-SCH40"
    assert materials[remap["3"]] == "Pipe-A106B-SCH80"


def test_merge_refuses_unit_mismatch(example_doc, split_paths):
    other = load(split_paths[0])
    other.header_lines = [
        "UNITS-CO-ORDS MM" if line.startswith("UNITS-CO-ORDS") else line
        for line in other.header_lines
    ]
    with pytest.raises(MergeError):
        merge_documents([example_doc, other])
