"""Sheet splitting by distance, source audit conventions, UCI passthrough,
and the not-to-scale render mode."""

import pytest

from pcf import (
    ProjectConfig,
    RenderOptions,
    default_split_distance,
    derive_welds,
    is_sheet_pcf,
    load_config,
    sanitize_sheet_value,
    save_config,
    sheet_parent_stem,
    split_by_distance,
    split_by_key,
    survey_split_keys,
)


def _shift_tail(doc, offset=500.0):
    """Push the back half of the model far east: a fake disjoint export."""
    comps = doc.real_components()
    for comp in comps[len(comps) // 2:]:
        for attr in comp.attributes:
            if attr.key in ("END-POINT", "CENTRE-POINT", "BRANCH1-POINT",
                            "BRANCH2-POINT", "CO-ORDS"):
                tokens = attr.raw.split()
                tokens[1] = str(float(tokens[1]) + offset)
                attr.raw = "    " + "  ".join(tokens)
    return doc


# ---------------------------------------------------------------------------
# split by distance


def test_default_split_distance_by_units():
    assert default_split_distance("INCH") == 1.0
    assert default_split_distance("MM") == 25.0
    assert default_split_distance("CM") == 2.5


def test_connected_model_is_one_sheet(example_doc):
    result = split_by_distance(example_doc)
    assert len(result.parts) == 1
    assert len(result.parts[0].real_components()) == \
        len(example_doc.real_components())


def test_disjoint_model_splits_and_is_deterministic(example_doc):
    _shift_tail(example_doc)
    first = split_by_distance(example_doc)
    second = split_by_distance(example_doc)
    assert len(first.parts) == 2
    total = sum(len(p.real_components()) for p in first.parts)
    assert total == len(example_doc.real_components())
    # welds partition with the components, and repeat runs agree exactly
    assert sum(len(derive_welds(p)) for p in first.parts) == \
        len(derive_welds(example_doc))
    assert [len(p.real_components()) for p in first.parts] == \
        [len(p.real_components()) for p in second.parts]


def test_large_distance_keeps_one_sheet(example_doc):
    _shift_tail(example_doc)
    result = split_by_distance(example_doc, distance=1000.0)
    assert len(result.parts) == 1


# ---------------------------------------------------------------------------
# split by key


def _stamp_spools(doc, strip_index=None):
    """Stamp SPOOL-IDENTIFIER SP-1 / SP-2 on the halves of the model."""
    comps = doc.real_components()
    half = len(comps) // 2
    for n, comp in enumerate(comps):
        if n == strip_index:
            comp.remove("SPOOL-IDENTIFIER")
            continue
        comp.set("SPOOL-IDENTIFIER", "SP-1" if n < half else "SP-2")
    return doc


def test_split_by_key_partitions_by_value(example_doc):
    _stamp_spools(example_doc)
    result = split_by_key(example_doc, "SPOOL-IDENTIFIER")
    assert result.labels == ["SP-1", "SP-2"]
    assert sum(len(p.real_components()) for p in result.parts) == \
        len(example_doc.real_components())
    for label, part in zip(result.labels, result.parts):
        assert {c.get("SPOOL-IDENTIFIER") for c in part.real_components()} == {label}
    # welds partition with the components
    assert sum(len(derive_welds(p)) for p in result.parts) == \
        len(derive_welds(example_doc))


def test_split_by_key_attaches_unlabelled_neighbours(example_doc):
    _stamp_spools(example_doc, strip_index=1)
    result = split_by_key(example_doc, "SPOOL-IDENTIFIER")
    # the unlabelled component rode along; nothing was dropped
    assert sum(len(p.real_components()) for p in result.parts) == \
        len(example_doc.real_components())
    assert any("nearest labelled neighbour" in note for note in result.notes)


def test_split_by_pipeline_pseudo_key(example_doc):
    result = split_by_key(example_doc, "PIPELINE-REFERENCE")
    assert len(result.parts) == len(
        {p.reference for p in example_doc.pipelines if p.real_components()})


def test_survey_ranks_grouping_keys_first(example_doc):
    _stamp_spools(example_doc)
    surveys = survey_split_keys(example_doc)
    by_key = {s.key: s for s in surveys}
    spool = by_key["SPOOL-IDENTIFIER"]
    assert spool.is_candidate
    assert spool.coverage == 1.0
    assert spool.distinct == 2
    assert spool.cohesion == 1.0  # halves of a connected run are contiguous
    assert "PIPELINE-REFERENCE" in by_key
    # a real attribute outranks the pseudo-key on equal stats, and every
    # candidate sorts ahead of every non-candidate
    ranked = [s.key for s in surveys]
    assert ranked.index("SPOOL-IDENTIFIER") < ranked.index("PIPELINE-REFERENCE")
    first_non = next(i for i, s in enumerate(surveys) if not s.is_candidate)
    assert all(s.is_candidate for s in surveys[:first_non])


def test_survey_without_cohesion_is_pure_text_pass(example_doc):
    _stamp_spools(example_doc)
    surveys = survey_split_keys(example_doc, with_cohesion=False)
    assert all(s.cohesion is None for s in surveys)


# ---------------------------------------------------------------------------
# sheet naming / audit exclusion


def test_sheet_name_convention():
    assert is_sheet_pcf("line12_SHT_1.pcf")
    assert is_sheet_pcf("C:/job/working/line12_sht_02.pcf")
    assert not is_sheet_pcf("line12.pcf")
    assert not is_sheet_pcf("line12_SHT_1_extra.pcf")
    assert sheet_parent_stem("line12_SHT_3.pcf") == "line12"
    assert sheet_parent_stem("line12.pcf") == "line12"


def test_key_sheet_name_convention():
    assert is_sheet_pcf("line12_SPL_2458_CHWR_01.pcf")
    assert is_sheet_pcf("C:/job/working/line12_spl_A-2.pcf")
    assert not is_sheet_pcf("line12_SPLINE.pcf")  # needs the _SPL_ separator
    assert sheet_parent_stem("line12_SPL_2458_CHWR_01.pcf") == "line12"
    assert sanitize_sheet_value("2458_CHWR_01") == "2458_CHWR_01"
    assert sanitize_sheet_value('A/B "quoted" *?') == "A-B-quoted"
    assert sanitize_sheet_value("   ") == "NONE"


def test_project_config_new_fields_roundtrip(tmp_path):
    config = ProjectConfig(src_dir="C:/cad/isos", auto_split=True,
                          split_distance=50.0, not_to_scale=False,
                          split_key="SPOOL-IDENTIFIER")
    save_config(tmp_path, config)
    loaded = load_config(tmp_path)
    assert loaded.src_dir == "C:/cad/isos"
    assert loaded.auto_split is True
    assert loaded.split_distance == 50.0
    assert loaded.split_key == "SPOOL-IDENTIFIER"
    assert loaded.not_to_scale is False
    # not_to_scale flows into the render options
    assert loaded.render_options().not_to_scale is False
    assert ProjectConfig().render_options().not_to_scale is True


# ---------------------------------------------------------------------------
# UCI passthrough


def test_uci_reaches_welds_and_bom(example_doc, tmp_path):
    pytest.importorskip("fpdf")
    from pcf import render_pdf

    # stamp a UCI on every component, unique per index
    for n, comp in enumerate(example_doc.real_components()):
        comp.attributes.insert(1, type(comp.attributes[0])(
            f"    UNIQUE-COMPONENT-IDENTIFIER  UCI-{n:04d}"))
    welds = derive_welds(example_doc)
    assert all(w.uci for w in welds if w.source in ("explicit", "coupling"))

    result = render_pdf(example_doc, tmp_path / "uci.pdf", RenderOptions())
    assert all(w.uci for w in result.welds)
    assert any(line.ucis for line in result.bom)
    assert all(piece.uci for piece in result.cut_pieces)


# ---------------------------------------------------------------------------
# not-to-scale rendering


def test_nts_warps_page_only(example_doc, tmp_path):
    pytest.importorskip("fpdf")
    from pcf import render_pdf

    nts = render_pdf(example_doc, tmp_path / "nts.pdf",
                     RenderOptions(not_to_scale=True))
    true = render_pdf(example_doc, tmp_path / "true.pdf",
                      RenderOptions(not_to_scale=False))
    # page positions differ, world positions and counts do not
    assert [(w.x_mm, w.y_mm) for w in nts.welds] != \
        [(w.x_mm, w.y_mm) for w in true.welds]
    assert [(w.world_x, w.world_y, w.world_z) for w in nts.welds] == \
        [(w.world_x, w.world_y, w.world_z) for w in true.welds]
    # the numbers a fabricator reads never change with the warp
    assert [(p.label, p.cut_length) for p in nts.cut_pieces] == \
        [(p.label, p.cut_length) for p in true.cut_pieces]
    assert [(d.p_from, d.p_to) for d in nts.dimensions] == \
        [(d.p_from, d.p_to) for d in true.dimensions]
    assert [line.length_in for line in nts.bom] == \
        [line.length_in for line in true.bom]


def test_nts_render_is_deterministic(example_doc, tmp_path):
    pytest.importorskip("fpdf")
    from pcf import render_pdf

    first = render_pdf(example_doc, tmp_path / "a.pdf", RenderOptions())
    second = render_pdf(example_doc, tmp_path / "b.pdf", RenderOptions())
    assert [(w.x_mm, w.y_mm) for w in first.welds] == \
        [(w.x_mm, w.y_mm) for w in second.welds]
