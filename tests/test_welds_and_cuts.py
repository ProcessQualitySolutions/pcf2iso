"""Weld derivation and deterministic cut lengths."""

from pcf import build_cutlist, derive_welds


def test_weld_derivation(example_doc):
    welds = derive_welds(example_doc)
    assert [w.number for w in welds] == [1, 2, 3, 4, 5]
    labels = [w.label for w in welds]
    assert labels == ["SW", "SW", "SW", "SW", "FW"]
    sources = [w.source for w in welds]
    assert sources.count("coupling") == 4
    assert sources.count("set-on") == 1
    # gap couplings carry the modelled root gap
    gaps = [w.gap for w in welds if w.source == "coupling"]
    assert all(abs(g - 0.0625) < 1e-9 for g in gaps)


def test_weld_numbering_is_deterministic(example_doc, example_path):
    from pcf import load

    again = derive_welds(load(example_path))
    first = derive_welds(example_doc)
    assert [(w.number, w.label, w.xyz) for w in first] == \
           [(w.number, w.label, w.xyz) for w in again]


def test_cut_lengths_pure_geometry(example_doc):
    cuts = build_cutlist(example_doc)
    assert len(cuts) == 2
    by_dir = {c.direction: c for c in cuts}
    north = by_dir["NORTH"]
    assert abs(north.cut_length - (60.0 - 3.5625)) < 1e-9
    assert north.length_source == "geometry"
    # both ends of the north run land on modelled 1/16" gaps
    assert abs(north.end1_info.weld_gap - 0.0625) < 1e-9
    assert abs(north.end2_info.weld_gap - 0.0625) < 1e-9

    riser = by_dir["UP"]
    assert abs(riser.cut_length - (150.0 - 106.0625)) < 1e-9
    assert len(riser.branches) == 1
    branch = riser.branches[0]
    assert branch.direction == "EAST"
    assert abs(branch.distance_from_end1 - (130.0 - 106.0625)) < 1e-9
    assert branch.nps == '1"'


def test_cut_piece_length_override(example_doc):
    pipe = next(c for c in example_doc.real_components() if c.type == "PIPE")
    pipe.set("CUT-PIECE-LENGTH", "55.5")
    cuts = build_cutlist(example_doc)
    overridden = next(c for c in cuts if c.length_source == "cut-piece-length")
    assert overridden.cut_length == 55.5


def test_labels_longest_first(example_doc):
    cuts = build_cutlist(example_doc)
    ordered = sorted(cuts, key=lambda c: -c.cut_length)
    assert ordered[0].label.endswith("A")
    assert ordered[1].label.endswith("B")
