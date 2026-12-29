"""Zipmap JSON 1.1 builder and QC Database auto-numbering reconciliation.

Produces self-contained ``zipmap_json: "1.1"`` payloads ready for atomic
ingestion into ``qcdatabase.ai`` (one rasterized PNG display layer, optional
single-page source PDF, extracted title-block/BOM/cut-list metadata, and
per-schema point map items with stable ``bim_component_id`` values).

PyMuPDF (``fitz``) is imported lazily inside :func:`rasterize_pdf_to_png` so
``pcf2iso`` keeps zero extra dependencies whenever ``--zipmap`` is not used.
"""

from __future__ import annotations

import base64
import copy
import json
import math
import re
from pathlib import Path
from typing import Any

from .model import PcfDocument
from .render import RenderOptions, RenderResult, WeldPosition
from .units import coord_to_mm_factor, format_feet_inches

ZIPMAP_VERSION = "1.1"
# Placeholder schema identifier when the caller has not yet supplied the
# target project's MapItemSchema UUID via --zipmap-schema-id.
DEFAULT_ZIPMAP_SCHEMA_ID = "welds"
DEFAULT_ZIPMAP_DPI = 150

# Exact mirrors of qcdatabase.ai/mapping/zipmap.py so emitted items never
# collide with receiver DB fields or rejected privileged fields.
ITEM_DB_KEYS = frozenset({
    "id", "x", "y", "x2", "y2", "notes", "flag_rotation", "bim_component_id",
})
PRIVILEGED_ITEM_KEYS = frozenset({
    "status", "datetime_completed", "completed_by", "datetime_accepted",
    "accepted_by", "assigned_to", "parent_item", "repair_code",
    "repair_number", "repair_counters", "project_item_index", "label",
    "sheet_number", "drawing", "schema", "project", "tenant", "data",
    "created_at", "updated_at", "deleted_at",
})

_SS_RE = re.compile(r"\b(304|304L|316|316L|321|347|TP304|TP316|WP304|WP316|F304|F316|SS|STAINLESS)\b", re.I)
_AS_RE = re.compile(r"\b(P11|P22|P5|P9|P91|WP11|WP22|F11|F22|A335|CR-?MO|ALLOY)\b", re.I)
_CS_RE = re.compile(r"\b(A106|A53|A234|WPB|A105|A216|WCB|API\s*5L|X52|X60|X65|CS|CARBON)\b", re.I)


def _infer_material_code(description: str) -> str:
    text = description or ""
    if _SS_RE.search(text):
        return "SS"
    if _AS_RE.search(text):
        return "AS"
    if _CS_RE.search(text):
        return "CS"
    return ""


def parse_field_map(raw: dict[str, str] | str | Path | None) -> dict[str, str]:
    """Parse an optional ``--zipmap-field-map`` into ``{dst_key: src_field}``.

    Accepts a dict, a path to a JSON object file, an inline JSON object string,
    or comma-separated ``dst=src`` pairs. Rejects any destination key that
    collides with privileged or reserved Zipmap item DB keys.
    """
    if raw is None:
        return {}

    parsed: dict[str, str] = {}
    if isinstance(raw, dict):
        parsed = {str(k).strip(): str(v).strip() for k, v in raw.items()}
    else:
        text = str(raw).strip()
        if not text:
            return {}
        candidate_path = Path(text)
        if candidate_path.is_file():
            data = json.loads(candidate_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(f"zipmap field map file must contain a JSON object: {candidate_path}")
            parsed = {str(k).strip(): str(v).strip() for k, v in data.items()}
        elif text.startswith("{"):
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("zipmap field map JSON must be an object")
            parsed = {str(k).strip(): str(v).strip() for k, v in data.items()}
        else:
            for part in text.split(","):
                part = part.strip()
                if not part:
                    continue
                dst, sep, src = part.partition("=")
                if not sep or not dst.strip() or not src.strip():
                    raise ValueError(
                        f"zipmap field map expects dst=src pairs or JSON file, got: {part!r}"
                    )
                parsed[dst.strip()] = src.strip()

    for dst, src in parsed.items():
        if not dst or not src:
            raise ValueError("zipmap field map keys and source names must be non-empty")
        if dst in PRIVILEGED_ITEM_KEYS:
            raise ValueError(f"zipmap field map cannot target privileged field {dst!r}")
        if dst in ITEM_DB_KEYS:
            raise ValueError(f"zipmap field map cannot overwrite reserved item field {dst!r}")

    return parsed


def rasterize_pdf_to_png(pdf_source: str | Path | bytes, dpi: int = DEFAULT_ZIPMAP_DPI) -> tuple[bytes, int, int]:
    """Rasterize page 1 of a single-page PDF to PNG bytes using PyMuPDF.

    Returns ``(png_bytes, width, height)``. PyMuPDF is imported lazily here so
    non-zipmap callers remain free of the dependency.
    """
    if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi <= 0:
        raise ValueError(f"dpi must be a positive integer, got {dpi!r}")

    try:
        import fitz  # type: ignore
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(
            "PyMuPDF (fitz) is required to build Zipmap PNG payloads; "
            "install it with `pip install PyMuPDF`."
        ) from exc

    if isinstance(pdf_source, (bytes, bytearray)):
        pdf_doc = fitz.open(stream=bytes(pdf_source), filetype="pdf")
    else:
        pdf_doc = fitz.open(str(pdf_source))

    try:
        if len(pdf_doc) != 1:
            raise ValueError(f"Zipmap requires a single-page PDF, got {len(pdf_doc)} pages")
        page = pdf_doc[0]
        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        png_bytes = pix.tobytes("png")
        return png_bytes, int(pix.width), int(pix.height)
    finally:
        pdf_doc.close()


def weld_bim_component_id(weld: WeldPosition, stem: str) -> str:
    """Return a stable CAD/PCF identifier for a weld.

    Uses the PCF ``UNIQUE-COMPONENT-IDENTIFIER`` when present; otherwise emits
    a deterministic fallback ``PCF:<line_or_stem>:<spool_or_main>:W<num>``.
    """
    uci = (weld.uci or "").strip()
    if uci:
        return uci[:255]
    safe_stem = re.sub(r"\s+", "_", (stem or "ISO").strip()) or "ISO"
    safe_spool = re.sub(r"\s+", "_", (weld.spool or "MAIN").strip()) or "MAIN"
    return f"PCF:{safe_stem}:{safe_spool}:W{weld.number:02d}"[:255]


def _weld_notes(weld: WeldPosition) -> str:
    joins = weld.neighbors.replace(" | ", " to ") if weld.neighbors else ""
    bits = [weld.label, weld.joint or "", weld.nps]
    if joins:
        bits.append(f"joins {joins}")
    if weld.notes:
        bits.append(weld.notes)
    if weld.spool:
        bits.append(f"spool {weld.spool}")
    return " ".join(b for b in bits if b)


def _extract_schedule(doc: PcfDocument | None, options: RenderOptions | None) -> str:
    if options and options.properties:
        for k, v in options.properties.items():
            if k.strip().upper() in ("SCHEDULE", "SCH", "WALL", "WALL THICKNESS"):
                return str(v).strip()
    if doc is not None:
        for pipe in doc.pipelines:
            for key in ("SCHEDULE", "PIPING-SPEC", "ATTRIBUTE1"):
                val = pipe.get(key)
                if val and key == "SCHEDULE":
                    return val.strip()
    return ""


def _build_extracted_data(
    result: RenderResult,
    doc: PcfDocument | None,
    *,
    drawing_number: str,
    line_number: str,
    revision: str,
    project: str,
    job: str,
    options: RenderOptions | None,
) -> dict[str, Any]:
    units = doc.units_coords if doc is not None else "INCH"
    to_mm = coord_to_mm_factor(units)

    bom_rows: list[dict[str, Any]] = []
    for line in result.bom:
        is_linear = line.cls.upper() == "PIPE"
        qty_str = format_feet_inches(line.length_in) if is_linear else str(line.qty)
        bom_rows.append({
            "item_number": str(line.item),
            "description": line.description,
            "nps": line.nps,
            "class": line.cls,
            "quantity": qty_str,
            "is_linear_qty": is_linear,
            "unit_of_measurement": "FT" if is_linear else "EA",
            "material_code": _infer_material_code(line.description),
            "length_in": round(line.length_in, 3),
            "weight": round(line.weight, 3),
            "ucis": line.ucis,
        })

    cut_rows: list[dict[str, Any]] = []
    for piece in sorted(result.cut_pieces, key=lambda p: -p.cut_length):
        e1, e2 = piece.end1_info, piece.end2_info
        end_prep = [
            c for c in (
                e1.connection if e1 else "",
                e2.connection if e2 else "",
            )
            if c
        ]
        cut_rows.append({
            "piece_mark": piece.label,
            "material_category": "pipe",
            "size": piece.nps,
            "length": piece.cut_length_text(units),
            "length_mm": round(piece.cut_length * to_mm, 2),
            "quantity": 1,
            "end_prep": end_prep[:2],
            "spool": piece.spool or "",
            "uci": piece.uci or "",
        })

    title_block: dict[str, Any] = {
        "drawing_number": drawing_number,
        "line_number": line_number,
        "revision": revision,
        "project": project,
        "job": job,
        "date": (options.date if options else ""),
        "properties": dict(options.properties) if (options and options.properties) else {},
    }

    return {
        "drawing_number": drawing_number,
        "line_number": line_number,
        "revision": revision,
        "project": project,
        "job": job,
        "welded": bool(result.welds),
        "title_block": title_block,
        "bill_of_materials": bom_rows,
        "cut_list": cut_rows,
    }


def build_zipmap_document(
    pdf_path: str | Path,
    result: RenderResult,
    doc: PcfDocument | None = None,
    *,
    options: RenderOptions | None = None,
    title: str | None = None,
    drawing_number: str | None = None,
    revision: str | None = None,
    schema_id: str = DEFAULT_ZIPMAP_SCHEMA_ID,
    dpi: int = DEFAULT_ZIPMAP_DPI,
    embed_pdf: bool = True,
    field_map: dict[str, str] | str | Path | None = None,
    include_distractors: bool = False,
) -> dict[str, Any]:
    """Build a valid ``zipmap_json: "1.1"`` dictionary from a rendered PDF and RenderResult."""
    pdf_file = Path(pdf_path)
    pdf_bytes = pdf_file.read_bytes()
    png_bytes, width, height = rasterize_pdf_to_png(pdf_bytes, dpi=dpi)

    if result.page_width_mm <= 0 or result.page_height_mm <= 0:
        raise ValueError("RenderResult page dimensions must be positive")

    stem = pdf_file.stem
    dwg_no = (
        drawing_number
        if drawing_number is not None
        else (options.drawing_no if options and options.drawing_no else stem)
    ).strip()
    rev = (
        revision
        if revision is not None
        else (options.revision if options else "0")
    ).strip()
    line_no = (
        doc.pipelines[0].reference.strip()
        if (doc is not None and doc.pipelines and doc.pipelines[0].reference)
        else dwg_no
    )
    doc_title = (
        title if title is not None else (dwg_no or line_no or stem)
    ).strip()
    project = (options.project if options else "").strip()
    job = (options.job if options else "").strip()
    schedule = _extract_schedule(doc, options)

    fmap = parse_field_map(field_map)
    scale_x = width / result.page_width_mm
    scale_y = height / result.page_height_mm
    stem_for_bim = dwg_no or line_no or stem

    map_items: list[dict[str, Any]] = []
    for weld in result.welds:
        x_raw = weld.x_mm * scale_x
        y_raw = weld.y_mm * scale_y
        if not (math.isfinite(x_raw) and math.isfinite(y_raw)):
            raise ValueError(f"Non-finite weld coordinate for weld #{weld.number}")
        x = round(max(0.0, min(float(width), x_raw)), 2)
        y = round(max(0.0, min(float(height), y_raw)), 2)

        source_id = f"W{weld.number:02d}"
        bim_id = weld_bim_component_id(weld, stem_for_bim)
        item: dict[str, Any] = {
            "id": source_id,
            "x": x,
            "y": y,
            "x2": x,
            "y2": y,
            "bim_component_id": bim_id,
            "notes": _weld_notes(weld),
        }

        if fmap:
            source_values: dict[str, Any] = {
                "weld_number": weld.number,
                "weld_id": source_id,
                "weld_type": weld.label,
                "shop_or_field": weld.label,
                "joint": weld.joint or "",
                "joint_type": weld.joint or "",
                "nps": weld.nps,
                "schedule": schedule,
                "spool": weld.spool,
                "pipeline": weld.pipeline or line_no,
                "line_number": weld.pipeline or line_no,
                "description": weld.description or "",
                "neighbors": weld.neighbors,
                "uci": weld.uci,
                "drawing_number": dwg_no,
                "revision": rev,
            }
            for dst_key, src_name in fmap.items():
                if src_name not in source_values:
                    raise ValueError(
                        f"Unknown zipmap field map source {src_name!r}; "
                        f"supported: {', '.join(sorted(source_values))}"
                    )
                item[dst_key] = source_values[src_name]

        map_items.append(item)

    extracted_data = _build_extracted_data(
        result,
        doc,
        drawing_number=dwg_no,
        line_number=line_no,
        revision=rev,
        project=project,
        job=job,
        options=options,
    )
    if include_distractors:
        extracted_data["distractors_coord_system"] = "image_px_and_width_normalized_1000"
        extracted_data["distractors"] = [
            {
                "kind": d.kind,
                "subtype": d.subtype,
                "x": round(max(0.0, min(float(width), d.x_mm * scale_x)), 2),
                "y": round(max(0.0, min(float(height), d.y_mm * scale_y)), 2),
                "x_norm": d.x,
                "y_norm": d.y,
                "x_mm": d.x_mm,
                "y_mm": d.y_mm,
            }
            for d in result.distractors
        ]
        extracted_data["flange_tieins"] = [
            {
                "weld_number": t.weld_number,
                "id": f"W{t.weld_number:02d}",
                "x": round(max(0.0, min(float(width), t.x_mm * scale_x)), 2),
                "y": round(max(0.0, min(float(height), t.y_mm * scale_y)), 2),
                "x_norm": t.x,
                "y_norm": t.y,
                "x_mm": t.x_mm,
                "y_mm": t.y_mm,
                "joint": t.joint,
                "label": t.label,
                "nps": t.nps,
                "reason": t.reason,
            }
            for t in result.flange_tieins
        ]

    clean_schema_id = (schema_id or DEFAULT_ZIPMAP_SCHEMA_ID).strip()
    if not clean_schema_id:
        raise ValueError("schema_id must be a non-empty string")

    document: dict[str, Any] = {
        "zipmap_json": ZIPMAP_VERSION,
        "title": doc_title,
        "drawing_number": dwg_no,
        "revision": rev,
        "image": {"width": width, "height": height},
        "b64": base64.b64encode(png_bytes).decode("ascii"),
    }
    if embed_pdf:
        document["pdf"] = {"format": "pdf", "pages": 1}
        document["pdf_b64"] = base64.b64encode(pdf_bytes).decode("ascii")
    document["extracted_data"] = extracted_data
    document["map_item_datasets"] = [
        {
            "schema_id": clean_schema_id,
            "map_items": map_items,
        }
    ]
    return document


def write_zipmap(document: dict[str, Any], path: str | Path) -> Path:
    """Serialize a Zipmap JSON document to disk."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return out


def reconcile_zipmap(
    zipmap_doc: dict[str, Any],
    upload_response: dict[str, Any],
) -> dict[str, Any]:
    """Reconcile a local Zipmap JSON against a ``qcdatabase.ai`` upload response.

    Reads ``datasets[].items[]`` (``{id, source_id, label, bim_component_id}``)
    from ``upload_response``, matches each map item by
    ``(schema_id, bim_component_id)`` first and falls back to
    ``(schema_id, source_id)``. Deterministically rewrites ``item["id"]`` to
    the authoritative returned ``label`` without adding unknown keys onto
    ``map_items``, and records a top-level ``qcdb_sync`` provenance block.
    """
    synced = copy.deepcopy(zipmap_doc)
    doc_datasets = synced.get("map_item_datasets") or []
    resp_datasets = upload_response.get("datasets") or []

    by_bim: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
    by_src: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
    by_bim_any: dict[str, tuple[str, dict[str, Any]]] = {}
    by_src_any: dict[str, tuple[str, dict[str, Any]]] = {}

    for rds in resp_datasets:
        rsid = str(rds.get("schema_id") or "").strip()
        for ritem in rds.get("items") or []:
            bim = str(ritem.get("bim_component_id") or "").strip()
            src = ritem.get("source_id")
            src_str = str(src).strip() if src is not None else ""
            if bim:
                by_bim[(rsid, bim)] = (rsid, ritem)
                by_bim_any.setdefault(bim, (rsid, ritem))
            if src_str:
                by_src[(rsid, src_str)] = (rsid, ritem)
                by_src_any.setdefault(src_str, (rsid, ritem))

    single_dataset_fallback = len(doc_datasets) == 1 and len(resp_datasets) == 1

    sync_items: list[dict[str, Any]] = []
    any_auto_renamed = False
    unmatched_count = 0

    for ds in doc_datasets:
        sid = str(ds.get("schema_id") or "").strip()
        for item in ds.get("map_items") or []:
            orig_id = str(item.get("id") if item.get("id") is not None else "").strip()
            bim = str(item.get("bim_component_id") or "").strip()

            hit: tuple[str, dict[str, Any]] | None = None
            if bim and (sid, bim) in by_bim:
                hit = by_bim[(sid, bim)]
            elif orig_id and (sid, orig_id) in by_src:
                hit = by_src[(sid, orig_id)]
            elif single_dataset_fallback:
                if bim and bim in by_bim_any:
                    hit = by_bim_any[bim]
                elif orig_id and orig_id in by_src_any:
                    hit = by_src_any[orig_id]

            if hit is None:
                unmatched_count += 1
                continue

            resp_sid, ritem = hit
            returned_label = str(ritem.get("label") or orig_id).strip()
            resp_src = (
                str(ritem.get("source_id")).strip()
                if ritem.get("source_id") is not None
                else orig_id
            )
            renamed = returned_label != resp_src
            if renamed or returned_label != orig_id:
                any_auto_renamed = True

            # Only rewrite item["id"]; never attach non-schema keys onto map_items.
            item["id"] = returned_label

            sync_items.append({
                "schema_id": resp_sid or sid,
                "qcdb_id": str(ritem.get("id") or ""),
                "source_id": resp_src,
                "label": returned_label,
                "bim_component_id": ritem.get("bim_component_id") or bim or None,
                "renamed": renamed,
            })

    synced["qcdb_sync"] = {
        "qcdb_drawing_id": str(upload_response.get("drawing_id") or ""),
        "package_id": str(upload_response.get("package_id") or ""),
        "mode": str(upload_response.get("mode") or ""),
        "auto_renamed": any_auto_renamed,
        "matched_count": len(sync_items),
        "unmatched_count": unmatched_count,
        "items": sync_items,
    }
    return synced


def extract_label_map(synced_doc: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Build ``{drawing_number: {source_id_or_bim_id: authoritative_label}}``
    from a reconciled Zipmap document (for downstream tools such as
    ``idealized-synthetic-project --label-map``).
    """
    dwg_no = str(
        synced_doc.get("drawing_number")
        or synced_doc.get("title")
        or "UNKNOWN"
    ).strip()
    sync = synced_doc.get("qcdb_sync") or {}
    mapping: dict[str, str] = {}
    for entry in sync.get("items") or []:
        label = str(entry.get("label") or "").strip()
        if not label:
            continue
        src = str(entry.get("source_id") or "").strip()
        bim = str(entry.get("bim_component_id") or "").strip()
        if src:
            mapping[src] = label
        if bim:
            mapping[bim] = label
    return {dwg_no: mapping}
