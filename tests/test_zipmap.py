"""Tests for Zipmap JSON 1.1 emission (render_iso --zipmap) and reconciliation."""

from __future__ import annotations

import base64
import io
import json
import math
import sys
from pathlib import Path

import pytest

fpdf = pytest.importorskip("fpdf")
fitz = pytest.importorskip("fitz")
PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
DEMO_PCF = REPO / "examples" / "simple_spool" / "demo_spool.pcf"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import render_iso  # noqa: E402
import reconcile_zipmap as reconcile_cli  # noqa: E402
from pcf import (  # noqa: E402
    PRIVILEGED_ITEM_KEYS,
    ZIPMAP_VERSION,
    build_zipmap_document,
    extract_label_map,
    load,
    parse_document,
    parse_field_map,
    reconcile_zipmap,
    render_pdf,
    RenderOptions,
)


def _assert_zipmap_stages_1_to_4(doc: dict, *, expect_pdf: bool = True) -> tuple[int, int]:
    """Mirror every Stage 1-4 structural check from qcdatabase.ai/mapping/zipmap.py."""
    assert isinstance(doc, dict)
    assert doc.get("zipmap_json") == ZIPMAP_VERSION

    for key in ("title", "drawing_number", "revision"):
        assert isinstance(doc.get(key), str)

    assert isinstance(doc.get("extracted_data"), dict)

    # Stage 2: PNG
    b64 = doc.get("b64")
    assert isinstance(b64, str) and len(b64) > 0
    png_bytes = base64.b64decode(b64, validate=True)
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    with Image.open(io.BytesIO(png_bytes)) as img:
        actual_w, actual_h = img.size

    image_block = doc.get("image")
    assert isinstance(image_block, dict)
    assert image_block["width"] == actual_w
    assert image_block["height"] == actual_h

    # Stage 3: PDF + aggregate size budget (< 40M chars)
    pdf_b64 = doc.get("pdf_b64")
    pdf_block = doc.get("pdf")
    if expect_pdf:
        assert isinstance(pdf_block, dict)
        assert pdf_block.get("format") == "pdf"
        assert pdf_block.get("pages") == 1
        assert isinstance(pdf_b64, str) and len(pdf_b64) > 0
        pdf_bytes = base64.b64decode(pdf_b64, validate=True)
        assert pdf_bytes[:5] == b"%PDF-"
        with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf_doc:
            assert len(pdf_doc) == 1
    else:
        assert "pdf" not in doc
        assert "pdf_b64" not in doc

    total_b64 = len(b64) + (len(pdf_b64) if isinstance(pdf_b64, str) else 0)
    assert total_b64 < 40 * 1024 * 1024, f"Combined b64 too large: {total_b64}"

    # Stage 4: datasets + items
    datasets = doc.get("map_item_datasets")
    assert isinstance(datasets, list) and len(datasets) >= 1
    for ds in datasets:
        assert isinstance(ds, dict)
        assert isinstance(ds.get("schema_id"), str) and ds["schema_id"].strip()
        items = ds.get("map_items")
        assert isinstance(items, list)
        for item in items:
            assert isinstance(item, dict)
            assert isinstance(item.get("id"), str) and item["id"].strip()
            for ck in ("x", "y", "x2", "y2"):
                v = item.get(ck)
                assert not isinstance(v, bool) and isinstance(v, (int, float))
                assert math.isfinite(v)
            assert 0 <= item["x"] <= actual_w
            assert 0 <= item["y"] <= actual_h
            assert item["x2"] == item["x"]
            assert item["y2"] == item["y"]
            assert isinstance(item.get("bim_component_id"), str) and item["bim_component_id"].strip()
            assert isinstance(item.get("notes"), str)
            for priv in PRIVILEGED_ITEM_KEYS:
                assert priv not in item, f"Privileged key {priv!r} leaked onto map_item"

    return actual_w, actual_h


def test_render_iso_zipmap_end_to_end(tmp_path: Path):
    out_dir = tmp_path / "out"
    rc = render_iso.main([
        str(DEMO_PCF),
        "--out-dir", str(out_dir),
        "--project", "UNIT 42",
        "--job", "JOB-7701",
        "--drawing-no", "ISO-U42-1001-01",
        "--revision", "1",
        "--no-continuations",
        "--zipmap",
        "--zipmap-schema-id", "11111111-2222-3333-4444-555555555555",
        "--zipmap-dpi", "150",
    ])
    assert rc == 0

    zm_path = out_dir / "demo_spool.zipmap.json"
    assert zm_path.is_file()
    zm = json.loads(zm_path.read_text(encoding="utf-8"))

    w, h = _assert_zipmap_stages_1_to_4(zm, expect_pdf=True)
    # 11x17 tabloid @ 150 DPI is ~2550x1650 px
    assert 2400 <= w <= 2700
    assert 1550 <= h <= 1750

    assert zm["drawing_number"] == "ISO-U42-1001-01"
    assert zm["revision"] == "1"
    assert zm["map_item_datasets"][0]["schema_id"] == "11111111-2222-3333-4444-555555555555"

    items = zm["map_item_datasets"][0]["map_items"]
    assert len(items) > 0
    assert items[0]["id"] == "W01"
    assert items[0]["bim_component_id"].startswith("PCF:ISO-U42-1001-01:")

    # Extracted data populated
    ed = zm["extracted_data"]
    assert ed["drawing_number"] == "ISO-U42-1001-01"
    assert ed["revision"] == "1"
    assert ed["project"] == "UNIT 42"
    assert ed["job"] == "JOB-7701"
    assert isinstance(ed["title_block"], dict)
    assert isinstance(ed["bill_of_materials"], list) and len(ed["bill_of_materials"]) > 0
    assert isinstance(ed["cut_list"], list) and len(ed["cut_list"]) > 0

    pipe_rows = [b for b in ed["bill_of_materials"] if b["is_linear_qty"]]
    fitting_rows = [b for b in ed["bill_of_materials"] if not b["is_linear_qty"]]
    assert len(pipe_rows) > 0
    assert len(fitting_rows) > 0
    for row in ed["bill_of_materials"]:
        for req_key in ("item_number", "description", "nps", "quantity", "is_linear_qty", "material_code"):
            assert req_key in row


def test_render_iso_default_no_zipmap(tmp_path: Path):
    """Default render_iso.py (without --zipmap) stays 100% unchanged."""
    out_dir = tmp_path / "default_out"
    rc = render_iso.main([
        str(DEMO_PCF),
        "--out-dir", str(out_dir),
        "--no-continuations",
    ])
    assert rc == 0
    assert (out_dir / "demo_spool.pdf").is_file()
    assert not (out_dir / "demo_spool.zipmap.json").exists()


def test_zipmap_no_pdf_and_field_map(tmp_path: Path):
    out_dir = tmp_path / "no_pdf"
    rc = render_iso.main([
        str(DEMO_PCF),
        "--out-dir", str(out_dir),
        "--no-continuations",
        "--zipmap",
        "--zipmap-no-pdf",
        "--zipmap-dpi", "96",
        "--zipmap-field-map", "joint_type=joint,pipe_nps=nps,shop_field=weld_type",
    ])
    assert rc == 0
    zm = json.loads((out_dir / "demo_spool.zipmap.json").read_text(encoding="utf-8"))
    _assert_zipmap_stages_1_to_4(zm, expect_pdf=False)
    items = zm["map_item_datasets"][0]["map_items"]
    assert items[0]["pipe_nps"]
    assert items[0]["shop_field"] in ("SW", "FW", "FFW")
    assert "joint_type" in items[0]


def test_zipmap_field_map_rejects_privileged_keys(tmp_path: Path):
    with pytest.raises(ValueError, match="privileged"):
        parse_field_map("status=weld_type")
    with pytest.raises(ValueError, match="privileged"):
        parse_field_map("label=weld_id")
    with pytest.raises(ValueError, match="reserved"):
        parse_field_map("x=nps")

    fmap_file = tmp_path / "fmap.json"
    fmap_file.write_text(json.dumps({"weld_size": "nps", "line_no": "pipeline"}), encoding="utf-8")
    parsed = parse_field_map(str(fmap_file))
    assert parsed == {"weld_size": "nps", "line_no": "pipeline"}


def test_zipmap_uses_pcf_uci_as_bim_component_id(tmp_path: Path):
    """When a PCF WELD carries UNIQUE-COMPONENT-IDENTIFIER, bim_component_id uses it verbatim."""
    pcf_text = (
        "ISOGEN-FILES ISOGEN.FLS\r\n"
        "UNITS-BORE INCH\r\n"
        "UNITS-CO-ORDS INCH\r\n"
        "PIPELINE-REFERENCE 4-CS-2001-A2\r\n"
        "PIPE\r\n"
        "    END-POINT  0.0 0.0 0.0 4.0 BW\r\n"
        "    END-POINT  48.0 0.0 0.0 4.0 BW\r\n"
        "    ITEM-CODE  P1\r\n"
        "    SPOOL-IDENTIFIER  SP-01\r\n"
        "WELD\r\n"
        "    END-POINT  48.0 0.0 0.0 4.0\r\n"
        "    END-POINT  48.0 0.0 0.0 4.0\r\n"
        "    SKEY  WW\r\n"
        "    UNIQUE-COMPONENT-IDENTIFIER  CAD-GUID-WELD-0001\r\n"
        "PIPE\r\n"
        "    END-POINT  48.0 0.0 0.0 4.0 BW\r\n"
        "    END-POINT  96.0 0.0 0.0 4.0 BW\r\n"
        "    ITEM-CODE  P1\r\n"
        "    SPOOL-IDENTIFIER  SP-01\r\n"
        "MATERIALS\r\n"
        "ITEM-CODE P1\r\n"
        "    DESCRIPTION  PIPE SMLS A106-B SCH 40\r\n"
    )
    doc = parse_document(pcf_text)
    pdf_path = tmp_path / "uci_spool.pdf"
    opts = RenderOptions(drawing_no="ISO-UCI-01", revision="0")
    res = render_pdf(doc, pdf_path, opts)
    zm = build_zipmap_document(pdf_path, res, doc, options=opts, dpi=100)
    _assert_zipmap_stages_1_to_4(zm, expect_pdf=True)

    items = zm["map_item_datasets"][0]["map_items"]
    assert len(items) == 1
    assert items[0]["bim_component_id"] == "CAD-GUID-WELD-0001"
    assert items[0]["id"] == "W01"


def test_reconcile_zipmap_and_cli_label_map(tmp_path: Path):
    out_dir = tmp_path / "rec"
    rc = render_iso.main([
        str(DEMO_PCF),
        "--out-dir", str(out_dir),
        "--drawing-no", "ISO-REC-101",
        "--no-continuations",
        "--zipmap",
        "--zipmap-schema-id", "schema-welds-uuid",
        "--zipmap-dpi", "96",
    ])
    assert rc == 0
    zm_path = out_dir / "demo_spool.zipmap.json"
    orig_zm = json.loads(zm_path.read_text(encoding="utf-8"))
    orig_items = orig_zm["map_item_datasets"][0]["map_items"]
    assert len(orig_items) >= 2

    # Simulate a qcdatabase.ai Zipmap upload response with auto_rename=True (classic A0001..)
    resp_items = []
    for idx, it in enumerate(orig_items, start=1):
        resp_items.append({
            "id": f"qcdb-mi-{idx:04d}",
            # Test bim_component_id match on item 0 even if source_id differs, and source_id fallback on item 1
            "source_id": "DIFFERENT_SRC" if idx == 1 else it["id"],
            "label": f"A{idx:04d}",
            "bim_component_id": it["bim_component_id"] if idx != 2 else None,
        })

    upload_resp = {
        "drawing_id": "qcdb-dwg-999",
        "package_id": "qcdb-pkg-42",
        "mode": "append",
        "datasets": [
            {
                "schema_id": "schema-welds-uuid",
                "created": len(resp_items),
                "map_item_ids": [r["id"] for r in resp_items],
                "items": resp_items,
            }
        ],
    }

    # Library API test
    synced = reconcile_zipmap(orig_zm, upload_resp)
    # Original input must not be mutated
    assert orig_zm["map_item_datasets"][0]["map_items"][0]["id"] == "W01"

    # Reconciled document still passes all Stage 1-4 zipmap invariants!
    _assert_zipmap_stages_1_to_4(synced, expect_pdf=True)

    synced_items = synced["map_item_datasets"][0]["map_items"]
    for idx, it in enumerate(synced_items, start=1):
        assert it["id"] == f"A{idx:04d}"
        assert it["bim_component_id"] == orig_items[idx - 1]["bim_component_id"]
        # Ensure no extra provenance keys leaked onto map_items
        assert set(it.keys()) == {"id", "x", "y", "x2", "y2", "bim_component_id", "notes"}

    sync_meta = synced["qcdb_sync"]
    assert sync_meta["qcdb_drawing_id"] == "qcdb-dwg-999"
    assert sync_meta["package_id"] == "qcdb-pkg-42"
    assert sync_meta["auto_renamed"] is True
    assert sync_meta["matched_count"] == len(orig_items)
    assert sync_meta["unmatched_count"] == 0

    # CLI test (-o and --emit-label-map)
    resp_path = tmp_path / "upload_resp.json"
    resp_path.write_text(json.dumps(upload_resp), encoding="utf-8")
    synced_path = tmp_path / "synced.zipmap.json"
    labels_path = tmp_path / "labels.json"

    rc2 = reconcile_cli.main([
        str(zm_path),
        str(resp_path),
        "-o", str(synced_path),
        "--emit-label-map", str(labels_path),
    ])
    assert rc2 == 0
    assert synced_path.is_file()
    assert labels_path.is_file()

    lmap = json.loads(labels_path.read_text(encoding="utf-8"))
    assert "ISO-REC-101" in lmap
    dwg_lmap = lmap["ISO-REC-101"]
    assert dwg_lmap[orig_items[0]["bim_component_id"]] == "A0001"
    assert dwg_lmap[orig_items[1]["id"]] == "A0002"

    # CLI test (--in-place)
    rc3 = reconcile_cli.main([str(zm_path), str(resp_path), "--in-place"])
    assert rc3 == 0
    reloaded = json.loads(zm_path.read_text(encoding="utf-8"))
    assert reloaded["map_item_datasets"][0]["map_items"][0]["id"] == "A0001"
    assert reloaded["qcdb_sync"]["qcdb_drawing_id"] == "qcdb-dwg-999"
