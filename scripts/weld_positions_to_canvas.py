"""Convert a drawing's weld positions into QCDatabase.AI map items.

Reads a <stem>_welds.csv produced by render_iso.py (positions are page mm,
top-left origin, y down) and emits JSON whose "items" array is shaped for
QCDatabase.AI's HTML5-canvas map system: pixel coordinates with origin at
the drawing image's TOP-LEFT corner, x right, y down -- the same convention
the PDF already uses, so the transform is one uniform scale, no flip:

    scale = canvas_width / page_width_mm

PCF welds are single POINT map items (label + x_position/y_position only);
rectangular extents are for .weldb boiler welds, so no second corner is
emitted. Items anchor to the physical weld dot -- the sheet no longer
draws numbered weld balloons (those live as an overlay layer in the
weld-tracking system), so the dot's page position is the only anchor and
the tracking system owns balloon placement and spacing from here.

Upload pipeline (QCDatabase.AI MCP tools):
  1. upload_drawing / upload_drawing_to_package with the rendered PDF
  2. get_drawing until pixel width/height are non-null
  3. this script with that --canvas-width (and --canvas-height as a check)
  4. list_map_item_schemas; build each item's "data" from this output's
     "source" fields (controlled-list fields take pseudo_code values)
  5. bulk_create_map_items(drawing_id, schema_id, items) -- atomic, <=500

Example:
    python weld_positions_to_canvas.py drawings/spool7_welds.csv \
        --canvas-width 3300 --canvas-height 2550 > spool7_items.json
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import _common  # noqa: F401  (bootstraps src/)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("csv_path", help="<stem>_welds.csv from render_iso.py")
    parser.add_argument("--canvas-width", type=float, required=True,
                        help="drawing image pixel width from get_drawing")
    parser.add_argument("--canvas-height", type=float, default=None,
                        help="drawing image pixel height from get_drawing; "
                             "used to verify aspect and flag out-of-bounds items")
    args = parser.parse_args(argv)

    path = Path(args.csv_path)
    if not path.is_file():
        raise SystemExit(f"not found: {path}")

    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise SystemExit(f"{path} has no welds")

    page_w = float(rows[0]["page_width_mm"])
    page_h = float(rows[0]["page_height_mm"])
    scale = args.canvas_width / page_w
    expected_height = page_h * scale

    warnings = []
    if args.canvas_height is not None:
        aspect_error = abs(args.canvas_height - expected_height) / expected_height
        if aspect_error > 0.02:
            warnings.append(
                f"canvas aspect mismatch: expected height ~{expected_height:.0f}px "
                f"for width {args.canvas_width:.0f}px, got {args.canvas_height:.0f}px "
                "- is this CSV from the same PDF that was uploaded?"
            )

    items = []
    out_of_bounds = []
    for row in rows:
        x = round(float(row["x_mm"]) * scale, 1)
        y = round(float(row["y_mm"]) * scale, 1)
        joins = row["neighbors"].replace(" | ", " to ")
        note_bits = [row["label"], row["joint"], row["nps"]]
        if joins:
            note_bits.append(f"joins {joins}")
        # Hybrid-split sheets declare inter-spool joints: "Field Weld" plus
        # the two spool ids ride along into the map item's notes.
        if row.get("notes"):
            note_bits.append(row["notes"])
        if row.get("spool"):
            note_bits.append(f"spool {row['spool']}")
        items.append({
            "label": row["weld_number"],
            "x_position": x,
            "y_position": y,
            "notes": " ".join(bit for bit in note_bits if bit),
            "source": {
                "weld_number": int(row["weld_number"]),
                "weld_type": row["label"],          # SW | FW | FFW
                "joint": row["joint"],              # BW | SW | FW ...
                "nps": row["nps"],
                "pipeline": row["pipeline"],
                "description": row["description"],
                "uci": row.get("uci", ""),
                "neighbors": row["neighbors"],
                "spool": row.get("spool", ""),
                "notes": row.get("notes", ""),
                "world_xyz": [float(row["world_x"]), float(row["world_y"]),
                              float(row["world_z"])],
            },
        })
        limit_h = args.canvas_height if args.canvas_height is not None else expected_height
        if not (0 <= x <= args.canvas_width and 0 <= y <= limit_h):
            out_of_bounds.append(int(row["weld_number"]))

    print(json.dumps({
        "source_csv": str(path),
        "coordinate_system": "HTML5 canvas pixels, origin top-left, y down "
                             "(QCDatabase.AI map items)",
        "page_width_mm": page_w,
        "page_height_mm": page_h,
        "canvas_width": args.canvas_width,
        "expected_canvas_height": round(expected_height, 1),
        "scale": round(scale, 6),
        "anchor": "dot",
        "geometry": "point",
        "weld_count": len(items),
        "out_of_bounds": out_of_bounds,
        "warnings": warnings,
        "items": items,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
