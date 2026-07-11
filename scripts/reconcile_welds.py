"""Carry weld identity across a revision by joining two _welds.csv files.

When the model changes and a drawing is re-rendered, the fresh ``_welds.csv``
has brand-new file-order ordinals -- but every weld that did not move keeps
its ``world_xyz``, and that 3D position is the only identity that survives a
re-render (file order, page scale, and view quadrant may all change). This
joins the previous, tracking-stamped CSV to the freshly rendered one by
``world_xyz`` within a tolerance and reports:

  * carried  -- matched welds; the old row's map_item_id is carried forward
                onto the new row (its tracking identity is preserved)
  * added    -- new welds with no match; they need a tracking number
  * removed  -- old welds (with a map_item_id) that vanished; their map item
                should be retired in the tracking system

That report is the context an agent needs to revise a drawing without
disturbing already-signed-off welds: carried welds keep their identity (query
the tracking system by map_item_id for their current number/status), added
and removed welds are the only deltas to act on.

  python reconcile_welds.py old/spool7_welds.csv drawings/spool7_welds.csv \
      [--tolerance 0.1] [--report text|json] [--write]

--write stamps the carried map_item_id values into the NEW csv in place;
without it the new CSV is left untouched and only the report is printed.
--tolerance is in the CSV's native coordinate units (welds that did not move
match at distance 0; the slack forgives a minor model nudge).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import _common  # noqa: F401  (bootstraps src/)
from _common import read_welds_csv, write_welds_rows

from pcf import DEFAULT_RECONCILE_TOLERANCE, reconcile_welds


def _report_text(result, old_name: str, new_name: str) -> str:
    lines = [f"{old_name} -> {new_name}",
             f"  carried: {len(result.carried)}   "
             f"added: {len(result.added)}   removed: {len(result.removed)}"]
    for c in result.carried:
        moved = "" if c.distance == 0 else f" (moved {c.distance:g})"
        renum = "" if c.old_weld_number == c.new_weld_number \
            else f" was #{c.old_weld_number}"
        idnote = f" map_item {c.map_item_id}" if c.map_item_id else " (untracked)"
        lines.append(f"  carry  #{c.new_weld_number}{renum}{idnote}{moved}")
    for a in result.added:
        xyz = ", ".join(f"{v:g}" for v in a.world_xyz)
        lines.append(f"  ADD    #{a.new_weld_number} at ({xyz}) -- needs a number")
    for r in result.removed:
        idnote = f"map_item {r.map_item_id}" if r.map_item_id else "(untracked)"
        lines.append(f"  REMOVE #{r.old_weld_number} {idnote} -- retire it")
    return "\n".join(lines)


def _report_json(result) -> str:
    return json.dumps({
        "carried": [vars(c) for c in result.carried],
        "added": [{"new_weld_number": a.new_weld_number,
                   "world_xyz": list(a.world_xyz)} for a in result.added],
        "removed": [vars(r) for r in result.removed],
        "summary": {"carried": len(result.carried),
                    "added": len(result.added),
                    "removed": len(result.removed)},
    }, indent=2)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("old_csv", help="previous, tracking-stamped _welds.csv")
    parser.add_argument("new_csv", help="freshly rendered _welds.csv")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_RECONCILE_TOLERANCE,
                        help="world-position join tolerance, native units "
                             f"(default {DEFAULT_RECONCILE_TOLERANCE})")
    parser.add_argument("--report", choices=["text", "json"], default="text")
    parser.add_argument("--write", action="store_true",
                        help="stamp carried map_item_id values into new_csv")
    args = parser.parse_args(argv)

    old_path, new_path = Path(args.old_csv), Path(args.new_csv)
    for path in (old_path, new_path):
        if not path.is_file():
            raise SystemExit(f"not found: {path}")

    _, old_rows = read_welds_csv(old_path)
    new_fields, new_rows = read_welds_csv(new_path)
    result = reconcile_welds(old_rows, new_rows, tolerance=args.tolerance)

    if args.write:
        carried_id = {c.new_weld_number: c.map_item_id
                      for c in result.carried if c.map_item_id}
        for row in new_rows:
            wn = str(row.get("weld_number", ""))
            if wn in carried_id:
                row["map_item_id"] = carried_id[wn]
        write_welds_rows(new_path, new_fields, new_rows)

    if args.report == "json":
        print(_report_json(result))
    else:
        print(_report_text(result, old_path.name, new_path.name))
        if args.write:
            carried_ids = sum(1 for c in result.carried if c.map_item_id)
            print(f"  wrote {carried_ids} carried map_item_id(s) into {new_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
