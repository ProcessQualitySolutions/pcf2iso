"""Reconcile a local .zipmap.json against a qcdatabase.ai Zipmap upload response.

When per-project auto-numbering (with ``auto_rename``) is enabled in
qcdatabase.ai, uploaded map items receive authoritative labels (e.g. ``A0001``)
that override the local source IDs (e.g. ``W01``). This script matches each
returned item back by ``(schema_id, bim_component_id)`` first (falling back to
``(schema_id, source_id)``), updates ``item["id"]`` to the authoritative label,
stores a top-level ``qcdb_sync`` provenance block, and optionally emits a flat
label-map JSON file for downstream tooling.

Usage:
    python scripts/reconcile_zipmap.py drawing.zipmap.json upload_response.json -o synced.zipmap.json
    python scripts/reconcile_zipmap.py drawing.zipmap.json upload_response.json --in-place
    python scripts/reconcile_zipmap.py drawing.zipmap.json upload_response.json --in-place --emit-label-map out_labels.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import _common  # noqa: F401  (bootstraps src/)
from pcf import extract_label_map, reconcile_zipmap, write_zipmap  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("zipmap_json", help="input <stem>.zipmap.json file")
    parser.add_argument("upload_response_json", help="qcdatabase.ai upload response JSON file")
    out_group = parser.add_mutually_exclusive_group()
    out_group.add_argument(
        "-o", "--output", metavar="PATH",
        help="write reconciled zipmap JSON to PATH",
    )
    out_group.add_argument(
        "--in-place", action="store_true",
        help="overwrite the input zipmap JSON file in place",
    )
    parser.add_argument(
        "--emit-label-map", metavar="PATH", default=None,
        help="emit {drawing_number: {source_id_or_bim_id: authoritative_label}} JSON to PATH",
    )
    parser.add_argument(
        "--merge-label-map", action="store_true",
        help="when used with --emit-label-map, merge into an existing label-map JSON file if present",
    )
    args = parser.parse_args(argv)

    zm_path = Path(args.zipmap_json)
    resp_path = Path(args.upload_response_json)
    if not zm_path.is_file():
        raise SystemExit(f"not found: {zm_path}")
    if not resp_path.is_file():
        raise SystemExit(f"not found: {resp_path}")

    zipmap_doc = json.loads(zm_path.read_text(encoding="utf-8"))
    upload_response = json.loads(resp_path.read_text(encoding="utf-8"))

    synced = reconcile_zipmap(zipmap_doc, upload_response)
    sync_meta = synced["qcdb_sync"]

    if args.in_place:
        write_zipmap(synced, zm_path)
        dest_desc = str(zm_path)
    elif args.output:
        write_zipmap(synced, Path(args.output))
        dest_desc = str(args.output)
    elif args.emit_label_map is None:
        print(json.dumps(synced, indent=2))
        dest_desc = "stdout"
    else:
        dest_desc = None

    if args.emit_label_map:
        lm_path = Path(args.emit_label_map)
        label_map = extract_label_map(synced)
        if args.merge_label_map and lm_path.is_file():
            existing = json.loads(lm_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                for dwg, mapping in label_map.items():
                    prev = existing.get(dwg)
                    if isinstance(prev, dict):
                        prev.update(mapping)
                    else:
                        existing[dwg] = mapping
                label_map = existing
        lm_path.parent.mkdir(parents=True, exist_ok=True)
        lm_path.write_text(json.dumps(label_map, indent=2), encoding="utf-8")

    summary = (
        f"reconciled {zm_path.name}: drawing_id={sync_meta['qcdb_drawing_id'] or '?'} "
        f"matched={sync_meta['matched_count']} unmatched={sync_meta['unmatched_count']} "
        f"auto_renamed={sync_meta['auto_renamed']}"
    )
    if dest_desc == "stdout":
        print(summary, file=sys.stderr)
    else:
        print(summary)
        if dest_desc:
            print(f"  zipmap     {dest_desc}")
        if args.emit_label_map:
            print(f"  label_map  {args.emit_label_map}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
