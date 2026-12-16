"""Create a PCF project workspace: source/, working/, drawings/, project.json.

The workspace convention keeps originals safe and settings persistent:

    <project>/
        project.json    north axis, view quadrant, paper, logo, company
                        block, standing quality requirements, drawing notes,
                        drawing properties, src folder, split policy
        wiki.md         running log of every change made by the tools
        source/         unaltered copies of the original PCFs; tools never
                        modify them (check_source.py audits them against
                        the src folder and pulls updates in)
        working/        split sheets (_SHT_N), merges, edited copies
        drawings/       PDFs + weld/BOM/cut CSVs + dimension sidecars

PCF exports usually live in a structured CAD/Autodesk folder that must not
be touched. Point the workspace at it with --src-dir: the folder is only
ever read, and check_source.py mirrors it into source/. When --src-dir is
given the root argument may be omitted -- the workspace is then created as
a `pcf2isometric` subfolder inside the src folder (outputs stay in one
place, the CAD files around them stay untouched). Prefer an entirely
separate root when the user wants one; wherever it lands, project.json
remembers src_dir.

Examples:
    python init_project.py ./job4711 --project "UNIT 4 BOILER" --job 4711
    python init_project.py --src-dir "C:/jobs/4711/Plant3D/Isometrics"
    python init_project.py ./job4711 --src-dir "C:/jobs/4711/Plant3D/Isometrics"
    python init_project.py . --north-axis X-decreasing --logo logo.png \
        --company "ACME MECHANICAL" --company "EL PASO TX" \
        --requirement "ASME B31.1" --requirement "VT ALL WELDS" \
        --note "PWHT REQUIRED" --property "LINE SPEC=CS150"
"""

from __future__ import annotations

import argparse
from pathlib import Path

from _common import parse_properties, print_workspace_guard  # also bootstraps src/

from pcf import (  # noqa: E402
    DEFAULT_WORKSPACE_NAME,
    ProjectConfig,
    init_project,
    log_to_wiki,
    save_config,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("root", nargs="?",
                        help="project folder (created if missing); may be "
                             "omitted when --src-dir is given (then "
                             f"<src-dir>/{DEFAULT_WORKSPACE_NAME} is used)")
    parser.add_argument("--src-dir", metavar="DIR",
                        help="the CAD-managed folder the PCF exports live in "
                             "(read-only; remembered in project.json for "
                             "check_source.py)")
    parser.add_argument("--north-axis", default="Y",
                        choices=["Y", "X", "Y-decreasing", "X-decreasing"])
    parser.add_argument("--quadrant", default="NE", choices=["NE", "NW", "SW", "SE"])
    parser.add_argument("--paper", default="tabloid",
                        choices=["tabloid", "tabloid-portrait", "a3", "letter", "a4"],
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

    src_dir = Path(args.src_dir).resolve() if args.src_dir else None
    if src_dir is not None and not src_dir.is_dir():
        raise SystemExit(f"--src-dir not found: {src_dir}")
    if args.root:
        root_arg = Path(args.root)
    elif src_dir is not None:
        root_arg = src_dir / DEFAULT_WORKSPACE_NAME
    else:
        raise SystemExit("give a project folder, or --src-dir to create a "
                         f"{DEFAULT_WORKSPACE_NAME}/ workspace inside the "
                         "CAD export folder")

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
        src_dir=str(src_dir) if src_dir else None,
    )
    root = init_project(root_arg, config)
    save_config(root, config)
    log_to_wiki(root, "project initialised"
                      + (f" (src folder: `{src_dir}`)" if src_dir else ""))
    print(f"project ready: {root}")
    if src_dir:
        print(f"  src folder (read-only): {src_dir}")
        print("  run check_source.py --pull to snapshot its PCFs into source/")
    else:
        print("  put original PCFs in source/ and never edit them there;")
    print("  tools write modified PCFs to working/ and artifacts to drawings/")
    # State the deliverable at the moment the workspace is created: this
    # tree IS the output. Anything that later hands over an archive of it
    # instead has gone wrong, and the guard below catches a src folder
    # that already has one sitting in it.
    print_workspace_guard(root, src_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
