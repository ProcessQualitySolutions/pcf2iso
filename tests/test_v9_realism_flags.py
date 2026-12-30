"""Tests for V9 opt-in realism simulation flags (WeldPoint-9B v3 training).

Verifies:
  1. Default production rendering is byte-identical / unaffected when flags are omitted
     (zero V9 hooks invoked, zero extra files emitted).
  2. All 6 new CLI flags (+ --emit-welds) are cleanly registered in _common.py and wired
     through render_iso.py.
  3. --sim-hand-x-welds draws deterministic jittered hand-drawn X weld marks instead of
     black dots while preserving exact weld count and coordinates.
  4. --sim-pipe-item-boxes places 2-4 square item-number boxes on straight pipe runs,
     records them as pipe_item_box distractors, and emits ZERO welds.
  5. --sim-detail-inset draws a miniature orthographic structural support detail box in a
     clear corner/margin (avoiding BOM/title block), records detail_inset, and emits ZERO welds.
  6. --sim-mixed-stroke-redline uses red (#b81818) & contrasting black strokes across pipes/dims
     and 1-2 fittings while keeping ALL reducers strictly unfilled/hollow (never filled triangles).
  7. --sim-welded-supports (none | pipe_shoe | welded_shoe | trunnion) adds 1-2 welded supports,
     matching BOM description, and ground-truth FW/shop welds with exact pipe attachment (x, y),
     NPS, and schedule into <stem>_welds.json (and ZERO when none).
  8. --sim-bolted-supports (none | bolt_shoe | ubolt | clamp | guide) adds 1-3 non-welded
     supports, matching non-welded BOM description, pipe_support distractors, and ZERO welds.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

from pcf import (
    BOLTED_SUPPORT_STYLES,
    WELDED_SUPPORT_STYLES,
    RenderOptions,
    build_welds_payload,
    parse_document,
    render,
    render_pdf,
)

fpdf = pytest.importorskip("fpdf")

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "scripts"
RENDER_ISO = SCRIPTS_DIR / "render_iso.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common  # noqa: E402


_V9_TEST_PCF = """\
ISOGEN-FILES ISOGEN.FLS
UNITS-BORE INCH
UNITS-CO-ORDS INCH
UNITS-WEIGHT LBS
PIPELINE-REFERENCE V9-REAL-701
    PIPING-SPEC  CS150
FLANGE
    END-POINT  0.0000  0.0000  100.0000  4.0000  FL
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    SKEY  FLWN
    ITEM-CODE  1
    CATEGORY  FABRICATION
WELD
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  3.0000  0.0000  100.0000  4.0000  BW
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    ITEM-CODE  2
    CATEGORY  FABRICATION
WELD
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
REDUCER-CONCENTRIC
    END-POINT  103.0000  0.0000  100.0000  4.0000  BW
    END-POINT  107.0000  0.0000  100.0000  2.0000  BW
    SKEY  RCBW
    ITEM-CODE  3
    CATEGORY  FABRICATION
WELD
    END-POINT  107.0000  0.0000  100.0000  2.0000  BW
    END-POINT  107.0000  0.0000  100.0000  2.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
PIPE
    END-POINT  107.0000  0.0000  100.0000  2.0000  BW
    END-POINT  197.0000  0.0000  100.0000  2.0000  BW
    ITEM-CODE  4
    CATEGORY  FABRICATION
WELD
    END-POINT  197.0000  0.0000  100.0000  2.0000  BW
    END-POINT  197.0000  0.0000  100.0000  2.0000  BW
    SKEY  WW
    CATEGORY  FABRICATION
ELBOW
    END-POINT  197.0000  0.0000  100.0000  2.0000  BW
    END-POINT  200.0000  0.0000  103.0000  2.0000  BW
    CENTRE-POINT  200.0000  0.0000  100.0000
    SKEY  ELBW
    ANGLE  9000
    ITEM-CODE  5
    CATEGORY  FABRICATION
WELD
    END-POINT  200.0000  0.0000  103.0000  2.0000  BW
    END-POINT  200.0000  0.0000  103.0000  2.0000  BW
    SKEY  WS
    CATEGORY  ERECTION
PIPE
    END-POINT  200.0000  0.0000  103.0000  2.0000  BW
    END-POINT  200.0000  0.0000  193.0000  2.0000  PL
    ITEM-CODE  4
    CATEGORY  FABRICATION
MATERIALS
ITEM-CODE  1
    DESCRIPTION  4 in WN Flange 150# A105
ITEM-CODE  2
    DESCRIPTION  4 in Pipe STD A106B
ITEM-CODE  3
    DESCRIPTION  4 x 2 in Concentric Reducer STD
ITEM-CODE  4
    DESCRIPTION  2 in Pipe Sch 80 A106B
ITEM-CODE  5
    DESCRIPTION  2 in 90 Elbow LR BW Sch 80
"""


def _extract_pdf_text(pdf_path: Path) -> str:
    try:
        import fitz  # type: ignore
    except ImportError:
        return ""
    with fitz.open(pdf_path) as doc:
        return "\n".join(page.get_text("text") for page in doc)


def _strip_pdf_dates(raw: bytes) -> bytes:
    """Strip fpdf2 /CreationDate timestamp so two identical renders compare byte-for-byte."""
    return re.sub(rb"/CreationDate\s*\([^)]*\)", b"/CreationDate (FIXED)", raw)


def test_v9_defaults_byte_identical_and_zero_hooks(tmp_path: Path, monkeypatch) -> None:
    opts = RenderOptions()
    assert opts.hand_x_welds is False
    assert opts.add_pipe_item_boxes is False
    assert opts.add_detail_inset is False
    assert opts.mixed_stroke_redline is False
    assert opts.welded_supports == "none"
    assert opts.bolted_supports == "none"

    for fn_name in (
        "draw_hand_x_weld_symbol",
        "draw_pipe_item_boxes",
        "draw_detail_inset",
        "select_mixed_stroke_redline",
        "draw_welded_supports",
        "draw_bolted_supports",
    ):
        monkeypatch.setattr(
            render,
            fn_name,
            lambda *a, _n=fn_name, **kw: pytest.fail(f"V9 helper {_n} ran under defaults"),
        )

    doc = parse_document(_V9_TEST_PCF)
    pdf_a = tmp_path / "default_a.pdf"
    pdf_b = tmp_path / "default_b.pdf"
    res_a = render_pdf(doc, pdf_a, RenderOptions(drawing_no="V9-DEF", date="2026-01-15"))
    res_b = render_pdf(
        doc,
        pdf_b,
        RenderOptions(
            drawing_no="V9-DEF",
            date="2026-01-15",
            welded_supports="none",
            bolted_supports="none",
        ),
    )

    assert len(res_a.welds) == len(res_b.welds) == 5
    assert not any(w.joint == "FW" for w in res_a.welds)
    assert len(res_a.bom) == len(res_b.bom) == 5
    assert _strip_pdf_dates(pdf_a.read_bytes()) == _strip_pdf_dates(pdf_b.read_bytes())


def test_v9_cli_flags_registered_and_parse_cleanly() -> None:
    parser = argparse.ArgumentParser(prog="render_iso.py")
    _common.add_render_style_flags(parser)
    help_text = parser.format_help()

    for flag in (
        "--sim-hand-x-welds",
        "--sim-pipe-item-boxes",
        "--sim-detail-inset",
        "--sim-mixed-stroke-redline",
        "--sim-welded-supports",
        "--sim-bolted-supports",
        "--emit-welds",
    ):
        assert flag in help_text

    # Defaults when omitted
    empty = parser.parse_args([])
    assert empty.welded_supports == "none"
    assert empty.bolted_supports == "none"
    assert empty.emit_welds is False

    parsed = parser.parse_args([
        "--sim-hand-x-welds",
        "--sim-pipe-item-boxes",
        "--sim-detail-inset",
        "--sim-mixed-stroke-redline",
        "--sim-welded-supports", "trunnion",
        "--sim-bolted-supports", "ubolt",
        "--emit-welds",
        "--sim-emit-distractors",
    ])
    ov = _common.render_style_overrides(parsed)
    assert ov["hand_x_welds"] is True
    assert ov["add_pipe_item_boxes"] is True
    assert ov["add_detail_inset"] is True
    assert ov["mixed_stroke_redline"] is True
    assert ov["welded_supports"] == "trunnion"
    assert ov["bolted_supports"] == "ubolt"
    assert parsed.emit_welds is True
    assert parsed.emit_distractors is True


def test_v9_invalid_support_choices_rejected(tmp_path: Path) -> None:
    doc = parse_document(_V9_TEST_PCF)
    with pytest.raises(ValueError, match="welded supports"):
        render_pdf(doc, tmp_path / "bad_ws.pdf", RenderOptions(welded_supports="invalid"))
    with pytest.raises(ValueError, match="bolted supports"):
        render_pdf(doc, tmp_path / "bad_bs.pdf", RenderOptions(bolted_supports="invalid"))


def test_sim_hand_x_welds_replaces_dots_and_preserves_welds(
    tmp_path: Path, monkeypatch
) -> None:
    doc = parse_document(_V9_TEST_PCF)
    base_res = render_pdf(
        doc,
        tmp_path / "hx_base.pdf",
        RenderOptions(drawing_no="HX-01", sheet_theme="hand_drawn_grid"),
    )

    drawn_x_dots: list[tuple[float, float]] = []
    real_draw_hx = render.draw_hand_x_weld_symbol

    def _spy_hx(canvas, dot, *args, **kwargs):
        drawn_x_dots.append(dot)
        return real_draw_hx(canvas, dot, *args, **kwargs)

    monkeypatch.setattr(render, "draw_hand_x_weld_symbol", _spy_hx)
    monkeypatch.setattr(
        render,
        "_draw_weld_symbol",
        lambda *a, **kw: pytest.fail("_draw_weld_symbol should not run when hand_x_welds=True"),
    )

    out_pdf = tmp_path / "hx.pdf"
    res = render_pdf(
        doc,
        out_pdf,
        RenderOptions(drawing_no="HX-01", sheet_theme="hand_drawn_grid", hand_x_welds=True),
    )
    assert out_pdf.is_file() and out_pdf.stat().st_size > 1500
    assert len(drawn_x_dots) == len(base_res.welds) == 5
    assert len(res.welds) == len(base_res.welds) == 5
    assert [(w.x_mm, w.y_mm) for w in res.welds] == [(w.x_mm, w.y_mm) for w in base_res.welds]

    # Deterministic repeat render produces identical PDF bytes (modulo timestamp)
    out_pdf2 = tmp_path / "hx2.pdf"
    render_pdf(
        doc,
        out_pdf2,
        RenderOptions(drawing_no="HX-01", sheet_theme="hand_drawn_grid", hand_x_welds=True),
    )
    assert _strip_pdf_dates(out_pdf.read_bytes()) == _strip_pdf_dates(out_pdf2.read_bytes())


def test_sim_pipe_item_boxes_records_distractors_and_zero_welds(tmp_path: Path) -> None:
    doc = parse_document(_V9_TEST_PCF)
    base_res = render_pdf(doc, tmp_path / "pib_base.pdf", RenderOptions(drawing_no="PIB-01"))

    out_pdf = tmp_path / "pib.pdf"
    res = render_pdf(
        doc,
        out_pdf,
        RenderOptions(drawing_no="PIB-01", sheet_theme="isogen", add_pipe_item_boxes=True),
    )
    assert out_pdf.is_file() and out_pdf.stat().st_size > 1500
    assert len(res.welds) == len(base_res.welds) == 5

    boxes = [d for d in res.distractors if d.kind == "pipe_item_box"]
    assert 2 <= len(boxes) <= 4
    norm_scale = 1000.0 / float(res.page_width_mm)
    weld_norm = [(w.x_mm * norm_scale, w.y_mm * norm_scale) for w in res.welds]
    for b in boxes:
        min_d = min(math.hypot(b.x - wx, b.y - wy) for wx, wy in weld_norm)
        assert min_d >= 6.0 - 0.05


def test_sim_detail_inset_records_center_and_zero_welds(tmp_path: Path) -> None:
    doc = parse_document(_V9_TEST_PCF)
    base_res = render_pdf(doc, tmp_path / "det_base.pdf", RenderOptions(drawing_no="DET-01"))

    out_pdf = tmp_path / "det.pdf"
    res = render_pdf(
        doc,
        out_pdf,
        RenderOptions(drawing_no="DET-01", sheet_theme="classic", add_detail_inset=True),
    )
    assert out_pdf.is_file() and out_pdf.stat().st_size > 1500
    assert len(res.welds) == len(base_res.welds) == 5

    insets = [d for d in res.distractors if d.kind == "detail_inset"]
    assert len(insets) == 1
    assert insets[0].subtype in ("angle_supports", "pipe_shoe", "guide_clamp")

    text = _extract_pdf_text(out_pdf).upper()
    if text.strip():
        assert ("DETAIL 1" in text) or ("DETAIL A" in text) or ("DETAIL B" in text)


def test_sim_mixed_stroke_redline_and_reducers_never_filled(
    tmp_path: Path, monkeypatch
) -> None:
    doc = parse_document(_V9_TEST_PCF)
    base_res = render_pdf(doc, tmp_path / "msr_base.pdf", RenderOptions(drawing_no="MSR-BASE"))

    # Verify _draw_reducer NEVER fills polygons (always hollow 4-vertex polyline)
    orig_draw_reducer = render._draw_reducer
    reducer_calls = 0

    def _spy_reducer(canvas, proj, comp, eps, run=None):
        nonlocal reducer_calls
        reducer_calls += 1
        orig_polygon = canvas.pdf.polygon

        def _forbid_fill(*a, **kw):
            style = kw.get("style", a[1] if len(a) > 1 else "")
            if "F" in str(style).upper():
                pytest.fail("Reducer must NEVER be rendered as a filled polygon/triangle!")
            return orig_polygon(*a, **kw)

        canvas.pdf.polygon = _forbid_fill
        try:
            return orig_draw_reducer(canvas, proj, comp, eps, run)
        finally:
            canvas.pdf.polygon = orig_polygon

    monkeypatch.setattr(render, "_draw_reducer", _spy_reducer)

    seen_main_colors: set[tuple[int, int, int]] = set()
    real_select = render.select_mixed_stroke_redline

    def _spy_select(comps, seed_text):
        main_rgb, contrast_rgb, ids = real_select(comps, seed_text)
        seen_main_colors.add(main_rgb)
        assert {main_rgb, contrast_rgb} == {(184, 24, 24), (0, 0, 0)}
        assert 1 <= len(ids) <= 2
        return main_rgb, contrast_rgb, ids

    monkeypatch.setattr(render, "select_mixed_stroke_redline", _spy_select)

    for i in range(6):
        out_pdf = tmp_path / f"msr_{i}.pdf"
        res = render_pdf(
            doc,
            out_pdf,
            RenderOptions(drawing_no=f"MSR-SEED-{i}", mixed_stroke_redline=True),
        )
        assert out_pdf.is_file() and out_pdf.stat().st_size > 1200
        assert len(res.welds) == len(base_res.welds) == 5

    assert reducer_calls == 6
    assert (184, 24, 24) in seen_main_colors


@pytest.mark.parametrize(
    "style,expected_bom_desc",
    [
        ("pipe_shoe", "PIPE SHOE, CS"),
        ("welded_shoe", "WELDED PIPE SHOE, CS"),
        ("trunnion", "TRUNNION SUPPORT, SCH 80 PIPE"),
    ],
)
def test_sim_welded_supports_emits_fw_shop_welds_and_bom(
    tmp_path: Path, style: str, expected_bom_desc: str
) -> None:
    doc = parse_document(_V9_TEST_PCF)
    base_res = render_pdf(doc, tmp_path / "ws_base.pdf", RenderOptions(drawing_no=f"WS-{style}"))
    assert len(base_res.welds) == 5
    assert not any(w.joint == "FW" for w in base_res.welds)

    out_pdf = tmp_path / f"ws_{style}.pdf"
    res = render_pdf(
        doc,
        out_pdf,
        RenderOptions(drawing_no=f"WS-{style}", welded_supports=style),
    )
    assert out_pdf.is_file() and out_pdf.stat().st_size > 1500

    # 1-2 extra FW shop welds emitted
    extra_welds = res.welds[len(base_res.welds):]
    assert 1 <= len(extra_welds) <= 2
    for w in extra_welds:
        assert w.joint == "FW"
        assert w.label == "SW"
        assert w.nps in ('4"', '2"')
        assert w.schedule in ("STD", "SCH 80")
        assert 0.0 < w.x_mm < res.page_width_mm
        assert 0.0 < w.y_mm < res.page_height_mm
        # Well separated from all original welds
        for bw in base_res.welds:
            assert math.hypot(w.x_mm - bw.x_mm, w.y_mm - bw.y_mm) >= 3.5

    # Matching BOM row present in RenderResult.bom and on the PDF
    sup_bom = [b for b in res.bom if b.description == expected_bom_desc]
    assert len(sup_bom) == 1
    assert sup_bom[0].qty == len(extra_welds)

    text = _extract_pdf_text(out_pdf).upper()
    if text.strip():
        assert expected_bom_desc.upper() in text

    # Payload JSON carries exact joint_type="FW", shop_or_field="shop", matching NPS & schedule
    payload = build_welds_payload(res, doc=doc)
    fw_entries = [w for w in payload["welds"] if w["joint_type"] == "FW"]
    assert len(fw_entries) == len(extra_welds)
    norm_scale = 1000.0 / float(res.page_width_mm)
    for w_json, w_pos in zip(fw_entries, extra_welds):
        assert w_json["joint_type"] == "FW"
        assert w_json["shop_or_field"] == "shop"
        assert w_json["nps"] == w_pos.nps
        assert w_json["schedule"] == w_pos.schedule
        assert abs(w_json["x"] - round(w_pos.x_mm * norm_scale, 2)) <= 0.05
        assert abs(w_json["y"] - round(w_pos.y_mm * norm_scale, 2)) <= 0.05


@pytest.mark.parametrize(
    "style,expected_bom_desc",
    [
        ("bolt_shoe", "BOLT-ON PIPE SHOE, HDG"),
        ("ubolt", "U-BOLT GUIDE, CS"),
        ("clamp", "PIPE CLAMP, 2-BOLT"),
        ("guide", "SLIDING GUIDE SUPPORT"),
    ],
)
def test_sim_bolted_supports_zero_welds_and_bom_and_distractors(
    tmp_path: Path, style: str, expected_bom_desc: str
) -> None:
    doc = parse_document(_V9_TEST_PCF)
    base_res = render_pdf(doc, tmp_path / "bs_base.pdf", RenderOptions(drawing_no=f"BS-{style}"))

    out_pdf = tmp_path / f"bs_{style}.pdf"
    res = render_pdf(
        doc,
        out_pdf,
        RenderOptions(drawing_no=f"BS-{style}", bolted_supports=style),
    )
    assert out_pdf.is_file() and out_pdf.stat().st_size > 1500

    # Strictly ZERO extra welds!
    assert len(res.welds) == len(base_res.welds) == 5
    assert [(w.x_mm, w.y_mm) for w in res.welds] == [(w.x_mm, w.y_mm) for w in base_res.welds]

    # Non-welded BOM line present
    sup_bom = [b for b in res.bom if b.description == expected_bom_desc]
    assert len(sup_bom) == 1
    assert 1 <= sup_bom[0].qty <= 3

    text = _extract_pdf_text(out_pdf).upper()
    if text.strip():
        assert expected_bom_desc.upper() in text

    # Recorded as pipe_support in distractors
    sup_dists = [
        d for d in res.distractors
        if d.kind == "pipe_support" and d.subtype == f"bolted_{style}"
    ]
    assert len(sup_dists) == sup_bom[0].qty


def test_v9_cli_end_to_end_all_flags_and_json_export(tmp_path: Path) -> None:
    pcf_path = tmp_path / "v9_spool.pcf"
    pcf_path.write_text(_V9_TEST_PCF, encoding="utf-8")

    # 1) Default CLI run: zero JSON sidecars, zero FW welds
    base_dir = tmp_path / "base"
    proc_base = subprocess.run(
        [sys.executable, str(RENDER_ISO), str(pcf_path), "--out-dir", str(base_dir)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
    )
    assert proc_base.returncode == 0, proc_base.stderr
    assert not (base_dir / "v9_spool_welds.json").exists()
    assert not (base_dir / "v9_spool_distractors.json").exists()

    # 2) Explicit --sim-welded-supports none --sim-bolted-supports none --emit-welds
    none_dir = tmp_path / "none_mode"
    proc_none = subprocess.run(
        [
            sys.executable, str(RENDER_ISO), str(pcf_path),
            "--out-dir", str(none_dir),
            "--sim-welded-supports", "none",
            "--sim-bolted-supports", "none",
            "--emit-welds",
        ],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
    )
    assert proc_none.returncode == 0, proc_none.stderr
    none_welds = json.loads((none_dir / "v9_spool_welds.json").read_text(encoding="utf-8"))
    assert len(none_welds["welds"]) == 5
    assert not any(w["joint_type"] == "FW" for w in none_welds["welds"])
    assert (none_dir / "v9_spool_bom.csv").read_bytes() == (base_dir / "v9_spool_bom.csv").read_bytes()

    # 3) Full V9 CLI run combining ALL 6 flags + --emit-welds + --sim-emit-distractors
    v9_dir = tmp_path / "v9_full"
    proc_v9 = subprocess.run(
        [
            sys.executable, str(RENDER_ISO), str(pcf_path),
            "--out-dir", str(v9_dir),
            "--sheet-theme", "isogen",
            "--sim-hand-x-welds",
            "--sim-pipe-item-boxes",
            "--sim-detail-inset",
            "--sim-mixed-stroke-redline",
            "--sim-welded-supports", "welded_shoe",
            "--sim-bolted-supports", "guide",
            "--emit-welds",
            "--sim-emit-distractors",
        ],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
    )
    assert proc_v9.returncode == 0, proc_v9.stderr
    assert (v9_dir / "v9_spool.pdf").is_file()

    wjson = json.loads((v9_dir / "v9_spool_welds.json").read_text(encoding="utf-8"))
    djson = json.loads((v9_dir / "v9_spool_distractors.json").read_text(encoding="utf-8"))

    assert wjson["schema_version"] == "pcf2iso-welds-v1"
    fw_welds = [w for w in wjson["welds"] if w["joint_type"] == "FW"]
    assert 1 <= len(fw_welds) <= 2
    assert len(wjson["welds"]) == 5 + len(fw_welds)
    for fw in fw_welds:
        assert fw["shop_or_field"] == "shop"
        assert fw["nps"] in ('4"', '2"')
        assert fw["schedule"] in ("STD", "SCH 80")

    dist_kinds = {d["kind"] for d in djson["distractors"]}
    assert "pipe_item_box" in dist_kinds
    assert "detail_inset" in dist_kinds
    assert "pipe_support" in dist_kinds

    with (v9_dir / "v9_spool_bom.csv").open(newline="", encoding="utf-8") as fh:
        bom_descs = {r["description"] for r in csv.DictReader(fh)}
    assert "WELDED PIPE SHOE, CS" in bom_descs
    assert "SLIDING GUIDE SUPPORT" in bom_descs

    with (v9_dir / "v9_spool_welds.csv").open(newline="", encoding="utf-8") as fh:
        csv_welds = list(csv.DictReader(fh))
    assert len(csv_welds) == len(wjson["welds"])
    assert sum(1 for r in csv_welds if r["joint"] == "FW") == len(fw_welds)


def test_v9_exported_style_tuples() -> None:
    assert WELDED_SUPPORT_STYLES == ("none", "pipe_shoe", "welded_shoe", "trunnion")
    assert BOLTED_SUPPORT_STYLES == ("none", "bolt_shoe", "ubolt", "clamp", "guide")
