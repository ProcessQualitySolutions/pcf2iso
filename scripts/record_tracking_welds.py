"""Stamp the weld-tracking system's identity back onto a drawing's _welds.csv.

pcf2isometric owns no weld identity -- the render's ``weld_number`` is just a
provisional file-order ordinal. The real weld numbers live in the tracking
system (QCDatabase.AI map items). This is the pull-back: match each tracking
map item back to its ``_welds.csv`` row and write the map item's stable
``map_item_id`` into the row's ``map_item_id`` column, turning the CSV into a
durable crosswalk ``world_xyz <-> map_item_id``. The mutable weld number and
QC status are deliberately NOT copied -- they stay in the tracking system and
are fetched live by ``map_item_id`` when needed, so the CSV never goes stale.

Matching is by our uploaded label first (exact while numbers are untouched),
then by nearest page position (which survives relabelling, since the marker
stays where we drew it). Unmatched rows and unmatched map items are reported.

This script does no network I/O; the agent supplies the tracking data:

  1. get_drawing(drawing_id)                 -> pixel width  (--canvas-width)
  2. list_map_items(drawing_id, schema_id)   -> save JSON    (--map-items)
  3. python record_tracking_welds.py drawings/spool7_welds.csv \
         --map-items items.json --canvas-width 3300

Then upstream, agents keep the drawing current by re-fetching each row's
number/status from the tracking system with its recorded map_item_id.

--map-items accepts the raw list_map_items result (a JSON array, or an object
with an "items"/"map_items"/"data" array). Each item needs an id, a label,
and an x/y position.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import _common  # noqa: F401  (bootstraps src/)
from _common import read_welds_csv, write_welds_rows

from pcf import MapItem, match_map_items


def _get(obj: dict, *keys, default=None):
    for key in keys:
        if key in obj and obj[key] is not None:
            return obj[key]
    return default


def _parse_map_items(raw) -> list[MapItem]:
    """Normalise a list_map_items payload into MapItem records, defensively."""
    if isinstance(raw, dict):
        for key in ("items", "map_items", "data", "results"):
            if isinstance(raw.get(key), list):
                raw = raw[key]
                break
        else:
            raw = [raw]
    if not isinstance(raw, list):
        raise SystemExit("--map-items must be a JSON array or an object wrapping one")

    items: list[MapItem] = []
    skipped = 0
    for entry in raw:
        if not isinstance(entry, dict):
            skipped += 1
            continue
        mid = _get(entry, "map_item_id", "id", "item_id", "_id")
        label = _get(entry, "label", "name", "weld_number", default="")
        pos = entry.get("position") if isinstance(entry.get("position"), dict) else entry
        x = _get(pos, "x_position", "x", "x_px")
        y = _get(pos, "y_position", "y", "y_px")
        if mid is None or x is None or y is None:
            skipped += 1
            continue
        items.append(MapItem(map_item_id=str(mid), label=str(label),
                             x_px=float(x), y_px=float(y)))
    if skipped:
        print(f"note: skipped {skipped} map item(s) with no id/position",
              file=sys.stderr)
    return items


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("csv_path", help="<stem>_welds.csv to stamp")
    parser.add_argument("--map-items", required=True, metavar="JSON",
                        help="list_map_items output; file path or - for stdin")
    parser.add_argument("--canvas-width", type=float, required=True,
                        help="drawing image pixel width from get_drawing")
    parser.add_argument("--tolerance", type=float, default=None, metavar="PX",
                        help="position match tolerance in canvas pixels "
                             "(default 30)")
    parser.add_argument("--dry-run", action="store_true",
                        help="report matches without rewriting the CSV")
    args = parser.parse_args(argv)

    csv_path = Path(args.csv_path)
    if not csv_path.is_file():
        raise SystemExit(f"not found: {csv_path}")

    if args.map_items == "-":
        raw = json.load(sys.stdin)
    else:
        mi_path = Path(args.map_items)
        if not mi_path.is_file():
            raise SystemExit(f"not found: {mi_path}")
        raw = json.loads(mi_path.read_text(encoding="utf-8"))
    map_items = _parse_map_items(raw)
    if not map_items:
        raise SystemExit("no usable map items in --map-items")

    fields, rows = read_welds_csv(csv_path)
    tol = args.tolerance if args.tolerance is not None else 30.0
    result = match_map_items(rows, map_items, args.canvas_width, tolerance_px=tol)

    mapping = result.map_by_weld
    for row in rows:
        wn = str(row.get("weld_number", ""))
        if wn in mapping:
            row["map_item_id"] = mapping[wn]

    by_method = {}
    for m in result.matches:
        by_method[m.method] = by_method.get(m.method, 0) + 1
    method_note = ", ".join(f"{n} by {k}" for k, n in sorted(by_method.items()))
    print(f"{csv_path.name}: matched {len(result.matches)}/{len(rows)} welds"
          + (f" ({method_note})" if method_note else ""))
    if result.unmatched_welds:
        print(f"  no map item for weld(s): {', '.join(result.unmatched_welds)} "
              "(never uploaded?)")
    if result.unmatched_items:
        print(f"  {len(result.unmatched_items)} map item(s) matched no weld row "
              "(added in the field?): "
              + ", ".join(result.unmatched_items[:8])
              + (" ..." if len(result.unmatched_items) > 8 else ""))

    if args.dry_run:
        print("  dry run -- CSV not modified")
        return 0
    write_welds_rows(csv_path, fields, rows)
    print(f"  wrote map_item_id into {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
