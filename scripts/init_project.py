"""Create a PCF project workspace: source/, working/, drawings/, project.json.

The workspace convention keeps originals safe and settings persistent:

    <project>/
        project.json    north axis, view quadrant, paper, logo, company
                        block, standing quality requirements, drawing notes,
                        drawing properties
        wiki.md         running log of every change made by the tools
        source/         drop original PCFs here; tools never modify them
        working/        split parts, merges, edited copies
        drawings/       PDFs + weld CSVs + dimension sidecars

Examples:
    python init_project.py ./job4711 --project "UNIT 4 BOILER" --job 4711
    python init_project.py . --north-axis X-decreasing --logo logo.png \
        --company "ACME MECHANICAL" --company "EL PASO TX" \
        --requirement "ASME B31.1" --requirement "VT ALL WELDS" \
        --note "PWHT REQUIRED" --property "LINE SPEC=CS150"
"""

from __future__ import annotations

import argparse
from pathlib import Path

from _common import parse_properties  # also bootstraps src/

from pcf import ProjectConfig, init_project, log_to_wiki, save_config  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("root", help="project folder (created if missing)")
    parser.add_argument("--north-axis", default="Y",
                        choices=["Y", "X", "Y-decreasing", "X-decreasing"])
    parser.add_argument("--quadrant", default="NE", choices=["NE", "NW", "SW", "SE"])
    parser.add_argument("--paper", default="tabloid",
                        choices=["tabloid", "a3", "letter", "a4"],
                        help="sheet size (default tabloid = 11x17)")
    parser.add_argument("--logo", metavar="PATH")
    parser.add_argument("--company", action="append", metavar="LINE",
                        help="company block line; repeatable")
    parser.add_argument("--project", default="", help="PROJECT field")
    parser.add_argument("--job", default="", help="JOB field")
    parser.add_argument("--requirement", action="append", metavar="TEXT",
                        help="standing quality note; repeatable")
    parser.add_argument("--note", action="append", metavar="TEXT",
                        help="standing drawing note (numbered NOTES block on "
                             "every sheet, e.g. \"PWHT required\"); repeatable")
    parser.add_argument("--property", action="append", metavar="KEY=VALUE",
                        dest="properties",
                        help="standing drawing property for the title block "
                             "(e.g. \"LINE SPEC=CS150\"); repeatable")
    args = parser.parse_args(argv)

    config = ProjectConfig(
        north_axis=args.north_axis,
        quadrant=args.quadrant,
        paper=args.paper,
        logo_path=str(Path(args.logo).resolve()) if args.logo else None,
        company_lines=args.company or [],
        project=args.project,
        job=args.job,
        requirements=args.requirement or [],
        notes=args.note or [],
        properties=parse_properties(args.properties) or {},
    )
    root = init_project(args.root, config)
    save_config(root, config)
    log_to_wiki(root, "project initialised")
    print(f"project ready: {root}")
    print("  put original PCFs in source/ and never edit them there;")
    print("  tools write modified PCFs to working/ and artifacts to drawings/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
