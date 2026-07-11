"""Render PCF files to single-line isometric PDF drawings.

One invocation renders any number of files. Each PCF produces, side by
side in the project's drawings/ folder (or --out-dir):

    <stem>.pdf          the drawing (BOM, cut list, dims, weld dots)
    <stem>_welds.csv    every weld's number, type, page x/y (mm, top-left
                        origin) and 3D position -- ready for weld-map upload
    <stem>_bom.csv      the bill of materials (item, description, NPS, qty)
    <stem>_cuts.csv     the cut list (label, NPS, length, ends, branches)
    <stem>.dims.json    the dimension sidecar; edit it (suppress/override/
                        add) and re-render to change the callouts

Settings resolve project.json (found by walking up from the PCF) first,
then CLI flags override. North direction: --north-axis says which PCF axis
is plant north; --quadrant picks the viewing corner (rotate the drawing in
90-degree steps).

Balloon crowding (semantic control): when the user says the welds are too
crowded / need to be more spread out, pass --spread-welds; when they say
the welds are too spread out / should be packed closer, pass --pack-welds.
Each flag steps the project's remembered balloon_spread by x1.35 (repeat
the flag for a bigger step: --spread-welds --spread-welds), saves the new
value to project.json, and re-renders -- so the preference sticks for every
future drawing and for the weld positions exported to weld tracking.
--balloon-spread sets an absolute factor (1.0 = default, range 0.4-3.0).

Examples:
    python render_iso.py job/working/*.pcf
    python render_iso.py spool.pcf --quadrant SE --logo shop_logo.png
    python render_iso.py spool.pcf --spread-welds
    python render_iso.py spool.pcf --balloon-spread 1.0   # reset spacing
"""

from __future__ import annotations

import argparse
from pathlib import Path

from _common import collect_pcf_files, load_or_exit, parse_properties, render_artifacts

from pcf import find_project_root, load_config, log_to_wiki, save_config  # noqa: E402

_SPREAD_STEP = 1.35


def _resolve_balloon_spread(args, first_path) -> float | None:
    """Turn --balloon-spread / --spread-welds / --pack-welds into a factor.

    Returns None when no spacing flag was given (project.json or the 1.0
    default applies). Relative steps compound on the project's remembered
    value and the result is saved back to project.json so the preference
    sticks for future renders and weld-map exports.
    """
    if args.balloon_spread is None and not args.spread_welds and not args.pack_welds:
        return None
    if args.balloon_spread is not None and (args.spread_welds or args.pack_welds):
        raise SystemExit("use either --balloon-spread or --spread-welds/--pack-welds, not both")

    root = find_project_root(first_path)
    config = load_config(root) if root else None
    current = config.balloon_spread if config else 1.0

    if args.balloon_spread is not None:
        value = args.balloon_spread
    else:
        value = current * (_SPREAD_STEP ** args.spread_welds) \
            / (_SPREAD_STEP ** args.pack_welds)
    value = max(0.4, min(3.0, round(value, 3)))

    if root is not None and config is not None and value != config.balloon_spread:
        config.balloon_spread = value
        save_config(root, config)
        log_to_wiki(root, f"balloon spacing set to {value:.2f}x "
                          f"(was {current:.2f}x) - applies to all future renders")
        print(f"balloon spacing {current:.2f}x -> {value:.2f}x (saved to project.json)")
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--out-dir", metavar="DIR",
                        help="artifact folder (default: project drawings/)")
    parser.add_argument("--north-axis", choices=["Y", "X", "Y-decreasing", "X-decreasing"],
                        help="which PCF axis is plant north (default from project.json, else Y)")
    parser.add_argument("--quadrant", choices=["NE", "NW", "SW", "SE"],
                        help="isometric viewing corner (default NE)")
    parser.add_argument("--paper", choices=["tabloid", "a3", "letter", "a4"],
                        help="sheet size (default tabloid = 11x17)")
    parser.add_argument("--logo", metavar="PATH", help="company logo image")
    parser.add_argument("--project", help="PROJECT title-block field")
    parser.add_argument("--job", help="JOB title-block field")
    parser.add_argument("--drawing-no", help="DRAWING NO. override (default: file stem)")
    parser.add_argument("--revision", help="REV field (default 0)")
    parser.add_argument("--requirement", action="append", metavar="TEXT",
                        help="quality/requirements note; repeatable")
    parser.add_argument("--note", action="append", metavar="TEXT",
                        help="drawing note (numbered NOTES block on the sheet, "
                             "e.g. \"PWHT required\"); repeatable; ADDS to the "
                             "project's standing notes")
    parser.add_argument("--property", action="append", metavar="KEY=VALUE",
                        dest="properties",
                        help="drawing property for the title block "
                             "(e.g. \"LINE SPEC=CS150\"); repeatable; MERGES "
                             "into the project's standing properties")
    parser.add_argument("--no-dims", action="store_true", help="skip dimension callouts")
    parser.add_argument("--detect-ffw", action="store_true",
                        help="also derive field-fit welds at bare touching joints")
    parser.add_argument("--balloon-spread", type=float, metavar="FACTOR",
                        help="absolute balloon spacing factor (1.0 default, 0.4-3.0)")
    parser.add_argument("--spread-welds", action="count", default=0,
                        help="spread balloons further apart (x1.35 per use); saved to project.json")
    parser.add_argument("--pack-welds", action="count", default=0,
                        help="pack balloons closer together (/1.35 per use); saved to project.json")
    args = parser.parse_args(argv)

    files = collect_pcf_files(args.paths)
    balloon_spread = _resolve_balloon_spread(args, files[0])

    overrides = {
        "north_axis": args.north_axis,
        "quadrant": args.quadrant,
        "paper": args.paper,
        "logo_path": args.logo,
        "project": args.project,
        "job": args.job,
        "drawing_no": args.drawing_no,
        "revision": args.revision,
        "requirements": args.requirement,
        "notes": args.note,
        "properties": parse_properties(args.properties),
        "show_dimensions": False if args.no_dims else None,
        "detect_ffw": True if args.detect_ffw else None,
        "balloon_spread": balloon_spread,
    }
    overrides = {k: v for k, v in overrides.items() if v is not None}

    out_dir = Path(args.out_dir) if args.out_dir else None
    for path in files:
        doc = load_or_exit(path)
        result, (pdf_path, csv_path, dims_path, bom_path, cuts_path) = render_artifacts(
            doc, path, overrides, out_dir
        )
        print(f"{path.name}:")
        print(f"  drawing  {pdf_path}")
        print(f"  welds    {csv_path} ({len(result.welds)} welds)")
        print(f"  bom      {bom_path} ({len(result.bom)} rows)")
        print(f"  cuts     {cuts_path} ({len(result.cut_pieces)} pieces)")
        print(f"  dims     {dims_path} "
              f"({sum(1 for d in result.dimensions if not d.suppressed)} shown)")
        for warning in result.warnings:
            print(f"  WARNING: {warning}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
