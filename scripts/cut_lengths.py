"""Deterministic pipe cut lengths from END-POINT arithmetic. No inference.

For every PIPE in the file(s): cut length = distance between its two
END-POINTs, then any CUT-PIECE-LENGTH / CUT-PIECE-ALLOWANCE overrides from
the file are honoured. Weld root gaps that are modelled in the geometry
(gap couplings) are already netted out of the pipe endpoints and are
reported per end; for classic exports that model welds as zero-length WELD
records, pass --extra-gap to subtract a uniform gap at each such end.

Each piece reports what its ends connect to and every set-on branch along
it (distance from end 1, size, direction), so a piece can be laid out and
drilled without opening the drawing.

Examples:
    python cut_lengths.py job/working/spool7.pcf
    python cut_lengths.py job/source/ --csv cuts.csv
    python cut_lengths.py old_isogen.pcf --extra-gap 0.0625
"""

from __future__ import annotations

import argparse
import csv
import json

from _common import collect_pcf_files, load_or_exit

from pcf import build_cutlist  # noqa: E402
from pcf.units import coord_to_inch_factor, format_feet_inches  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--extra-gap", type=float, default=0.0, metavar="G",
                        help="gap (native units) subtracted per zero-length-weld end")
    parser.add_argument("--ffw-allow", type=float, default=0.0, metavar="IN",
                        help="inches added to cut length for each end meeting a FIELD_FIT weld")
    parser.add_argument("--sw-pullback", type=float, default=0.0, metavar="IN",
                        help="inches subtracted from cut length for each socket-weld end (unless FFW)")
    parser.add_argument("--csv", metavar="PATH", help="also write a CSV cut list")
    parser.add_argument("--json", action="store_true", help="emit JSON to stdout")
    args = parser.parse_args(argv)

    all_rows = []
    for path in collect_pcf_files(args.paths):
        doc = load_or_exit(path)
        factor = coord_to_inch_factor(doc.units_coords)
        pieces = build_cutlist(doc, extra_gap=args.extra_gap,
                               ffw_allow_in=args.ffw_allow,
                               sw_pullback_in=args.sw_pullback)

        if not args.json:
            print(f"\n=== {path} ({len(pieces)} cut pieces, units {doc.units_coords})")
        for piece in sorted(pieces, key=lambda p: -p.cut_length):
            row = {
                "file": str(path),
                "cut": piece.label,
                "item_code": piece.item_code,
                "description": piece.description,
                "spool": piece.spool,
                "pipeline": piece.pipeline,
                "nps": piece.nps,
                "cut_length": round(piece.cut_length, 4),
                "cut_length_text": format_feet_inches(piece.cut_length * factor),
                "raw_length": round(piece.raw_length, 4),
                "length_source": piece.length_source,
                "direction": piece.direction,
                "end1_connection": piece.end1_info.connection if piece.end1_info else None,
                "end1_joins": piece.end1_info.adjacent if piece.end1_info else None,
                "end1_weld_gap": piece.end1_info.weld_gap if piece.end1_info else None,
                "end2_connection": piece.end2_info.connection if piece.end2_info else None,
                "end2_joins": piece.end2_info.adjacent if piece.end2_info else None,
                "end2_weld_gap": piece.end2_info.weld_gap if piece.end2_info else None,
                "branches": [
                    {
                        "description": b.description,
                        "nps": b.nps,
                        "from_end1": round(b.distance_from_end1, 4),
                        "from_end1_text": format_feet_inches(b.distance_from_end1 * factor),
                        "direction": b.direction,
                    }
                    for b in piece.branches
                ],
                "uci": piece.uci,
            }
            all_rows.append(row)
            if not args.json:
                print(f"  CUT {piece.label:<8} {piece.nps:<7} "
                      f"{row['cut_length_text']:>12}  {piece.direction:<14} "
                      f"[{piece.length_source}]")
                if piece.end1_info and (piece.end1_info.adjacent or piece.end1_info.weld_gap):
                    gap = (f" gap={piece.end1_info.weld_gap:.4f}"
                           if piece.end1_info.weld_gap else "")
                    print(f"      end1 -> {piece.end1_info.adjacent or 'open'}{gap}")
                if piece.end2_info and (piece.end2_info.adjacent or piece.end2_info.weld_gap):
                    gap = (f" gap={piece.end2_info.weld_gap:.4f}"
                           if piece.end2_info.weld_gap else "")
                    print(f"      end2 -> {piece.end2_info.adjacent or 'open'}{gap}")
                for b in row["branches"]:
                    print(f"      branch {b['nps']} {b['direction']} @ "
                          f"{b['from_end1_text']} from end1 ({b['description']})")

    if args.json:
        print(json.dumps(all_rows, indent=2))

    if args.csv:
        fields = ["file", "cut", "item_code", "description", "spool", "pipeline",
                  "nps", "cut_length", "cut_length_text", "raw_length",
                  "length_source", "direction", "end1_connection", "end1_joins",
                  "end1_weld_gap", "end2_connection", "end2_joins", "end2_weld_gap",
                  "uci"]
        with open(args.csv, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(all_rows)
        print(f"\nwrote {args.csv} ({len(all_rows)} rows)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
