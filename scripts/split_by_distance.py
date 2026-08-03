"""Deterministically split a PCF into sheets by separation distance.

Components whose geometry lies within the split distance of each other stay
on one drawing; groups further apart become separate sheets. The default
distance is 1 inch (25 mm for metric files) in the file's native units;
override per run with --distance or persist a job-wide value with
--set-distance. Same file + same distance always yields the same sheets.

Two modes:

  check (default)   nothing is written. Prints (and with --json emits) the
                    proposed sheet list -- file names, component/weld counts,
                    pipelines -- plus the project's auto_split setting. Run
                    this before EVERY render of a master PCF; if it proposes
                    more than one sheet, ask the user "Would you like me to
                    split this into N drawings?" and show the listing
                    (unless auto_split is true, then just split).

  --apply           writes <stem>_SHT_1.pcf, _SHT_2.pcf, ... to the project
                    working/ folder (or --out-dir), archives anything it
                    replaces, and renders every sheet immediately. Sheets
                    are DERIVED files: they are excluded from the source
                    audit (check_source.py) and all CSV exports/uploads must
                    come from the sheets, never the master file.

Persisting policy (saved to project.json):
    --set-distance          store --distance as the job's split_distance
    --auto-split on|off     let the agent split without asking first

Examples:
    python split_by_distance.py source/line12.pcf
    python split_by_distance.py source/line12.pcf --json
    python split_by_distance.py source/line12.pcf --apply
    python split_by_distance.py source/line12.pcf --distance 50 --set-distance
    python split_by_distance.py source/line12.pcf --auto-split on
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from _common import collect_pcf_files, load_or_exit, render_artifacts

from pcf import (  # noqa: E402
    archive_file,
    bounding_box,
    default_split_distance,
    derive_welds,
    find_project_root,
    is_sheet_pcf,
    load_config,
    log_to_wiki,
    save,
    save_config,
    split_by_distance,
    working_dir_for,
)


def _sheet_plan(source: Path, parts) -> list[dict]:
    plan = []
    for n, part in enumerate(parts, start=1):
        pts = [p.xyz for c in part.real_components() for p in c.all_points()]
        box = bounding_box(pts)
        extent = ([round(b - a, 2) for a, b in zip(box[0], box[1])]
                  if box else [0, 0, 0])
        plan.append({
            "sheet": f"{source.stem}_SHT_{n}.pcf",
            "components": len(part.real_components()),
            "welds": len(derive_welds(part)),
            "pipelines": [p.reference for p in part.pipelines],
            "extent": extent,
        })
    return plan


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", help="the master .pcf file")
    parser.add_argument("--distance", type=float, metavar="D",
                        help="separation distance in the file's native units "
                             "(default: project split_distance, else 1 inch / 25 mm)")
    parser.add_argument("--apply", action="store_true",
                        help="write and render the sheets (default: check only)")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="machine-readable output")
    parser.add_argument("--out-dir", metavar="DIR",
                        help="sheet folder for --apply (default: project working/)")
    parser.add_argument("--no-render", action="store_true",
                        help="with --apply: write sheets without rendering "
                             "(bulk staging only -- render before presenting)")
    parser.add_argument("--spool-key", metavar="KEY",
                        help="hybrid mode: label each sheet's spools by this "
                             "attribute (e.g. SPOOL-IDENTIFIER) and declare "
                             "welds between spools as field welds (F.W. on "
                             "the sheet, 'Field Weld' in the welds CSV notes)")
    parser.add_argument("--set-distance", action="store_true",
                        help="save --distance to project.json as the job default")
    parser.add_argument("--auto-split", choices=["on", "off"],
                        help="save auto_split to project.json (on = the agent "
                             "splits without asking)")
    args = parser.parse_args(argv)

    source = collect_pcf_files([args.path])[0]
    if is_sheet_pcf(source):
        raise SystemExit(f"{source.name} is already a split sheet (_SHT_N); "
                         "split the master file instead")
    doc = load_or_exit(source)

    root = find_project_root(source)
    config = load_config(root) if root else None

    # Persist policy changes first so a bare policy call needs no split.
    if args.set_distance and args.distance is None:
        raise SystemExit("--set-distance needs --distance")
    if root is not None and config is not None:
        changed = []
        if args.set_distance:
            config.split_distance = args.distance
            changed.append(f"split_distance={args.distance:g}")
        if args.auto_split:
            config.auto_split = args.auto_split == "on"
            changed.append(f"auto_split={config.auto_split}")
        if changed:
            save_config(root, config)
            log_to_wiki(root, "split policy: " + ", ".join(changed))
            print(f"saved to project.json: {', '.join(changed)}")
    elif args.set_distance or args.auto_split:
        print("note: no project.json found -- policy flags not persisted")

    distance = args.distance
    if distance is None and config is not None and config.split_distance:
        distance = config.split_distance
    if distance is None:
        distance = default_split_distance(doc.units_coords)

    result = split_by_distance(doc, distance)
    plan = _sheet_plan(source, result.parts)
    auto_split = bool(config.auto_split) if config else False

    # Many near-empty sheets is the signature of a distance that is wrong
    # for this export -- a grouping key (spool id, line number) usually is
    # the better split. split_by_key.py surveys the options in one pass.
    tiny_sheets = sum(1 for entry in plan if entry["components"] <= 2)

    if not args.apply:
        if args.as_json:
            print(json.dumps({
                "file": str(source),
                "distance": distance,
                "units": doc.units_coords,
                "sheet_count": len(plan),
                "split_needed": len(plan) > 1,
                "auto_split": auto_split,
                "tiny_sheets": tiny_sheets,
                "hint": (f"{tiny_sheets} sheet(s) have <=2 components -- run "
                         "split_by_key.py to survey grouping keys instead"
                         if tiny_sheets else None),
                "sheets": plan,
            }, indent=2))
        else:
            print(f"{source.name}: {len(plan)} sheet(s) at "
                  f"{distance:g} {doc.units_coords} "
                  f"(auto_split {'on' if auto_split else 'off'})")
            for entry in plan:
                print(f"  {entry['sheet']}: {entry['components']} components, "
                      f"{entry['welds']} welds, "
                      f"pipelines {', '.join(entry['pipelines'])}")
            if len(plan) == 1:
                print("  no split needed")
            elif tiny_sheets:
                print(f"  note: {tiny_sheets} sheet(s) have <=2 components -- "
                      "run split_by_key.py to survey grouping keys instead")
        return 0

    if len(plan) == 1:
        print(f"{source.name} is one connected group at {distance:g} "
              f"{doc.units_coords} -- nothing to split")
        return 0

    out_dir = Path(args.out_dir) if args.out_dir else working_dir_for(source)
    out_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for n, part in enumerate(result.parts, start=1):
        target = out_dir / f"{source.stem}_SHT_{n}.pcf"
        if target.exists():
            archived = archive_file(target)
            print(f"archived previous {target.name} -> {archived}")
        save(part, target)
        written.append(target)
        print(f"wrote {target} ({len(part.real_components())} components)")

    if root is not None:
        log_to_wiki(root, f"split `{source.name}` by distance "
                          f"({distance:g} {doc.units_coords}) into "
                          + ", ".join(f"`{w.name}`" for w in written)
                          + " -- sheets are derived files, excluded from the "
                            "source audit; CSV exports come from the sheets")

    if not args.no_render:
        overrides = ({"spool_key": args.spool_key.strip().upper()}
                     if args.spool_key else {})
        # Render the in-memory parts directly -- the saved bytes ARE these
        # documents (lossless writer); re-parsing would double the cost.
        for target, part in zip(written, result.parts):
            render_result, paths = render_artifacts(part, target, dict(overrides))
            print(f"rendered {paths[0].name} ({len(render_result.welds)} welds)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
