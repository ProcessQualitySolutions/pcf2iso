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

Scale: drawings are schematic (NOT TO SCALE) by default -- pipe runs are
compressed/stretched into a readable range and the sheet is stamped NOT TO
SCALE bottom-left. If a valve still fits too small, the renderer tries a
fitting-first layout; if necessary the drawing asks for a review or split.
This warps only the picture; cut lengths, BOM totals and dimension text
always come from the true model. --to-scale disables it for
a render (or set "not_to_scale": false in project.json for the whole job).

Skew: piping that is flat to the ground but runs on a 45/135/225/315-degree
bearing projects as a dead vertical line in a strict isometric -- the same
line a riser draws. Sheets containing such a run are skewed about 10 degrees
off vertical so the two read apart (risers stay vertical). --skew-deg sets
the angle for a render; 0 renders a strict isometric.

Continuations: where the piping runs off a sheet, the drawing gets an arrow
and a block naming the NEXT RENDERED DRAWING plus that point's plant N/E/EL
coordinates. Which drawing that is can only be answered by the whole set, so
render a job's sheets together (a glob does this) rather than one at a time;
--peer adds files to resolve against without rendering them, and
--no-continuations turns the pass off. A sheet rendered alone resolves
nothing, and piping that continues past everything in the set falls back to
the PCF's own line reference with a warning.

Before rendering, each non-sheet file is checked for disconnected piping
groups (the split_by_distance.py check); a file that separates into
multiple drawings prints a warning -- split it first rather than rendering
a sheet with disjoint spools.

Examples:
    python render_iso.py job/working/*.pcf
    python render_iso.py spool.pcf --quadrant SE --logo shop_logo.png
    python render_iso.py spool.pcf --spread-welds
    python render_iso.py spool.pcf --balloon-spread 1.0   # reset spacing
    python render_iso.py spool.pcf --to-scale             # true-scale render
"""

from __future__ import annotations

import argparse
from pathlib import Path

from _common import (
    add_render_style_flags,
    render_style_overrides,
    collect_pcf_files,
    distractors_json_path,
    load_or_exit,
    parse_properties,
    print_workspace_guard,
    render_artifacts,
    resolve_render_options,
    welds_json_path,
)

from pcf import (  # noqa: E402
    DEFAULT_ZIPMAP_DPI,
    DEFAULT_ZIPMAP_SCHEMA_ID,
    ConnectivityGraph,
    build_continuation_map,
    build_zipmap_document,
    default_split_distance,
    find_project_root,
    is_sheet_pcf,
    load_config,
    log_to_wiki,
    parse_field_map,
    save_config,
    write_distractors_json,
    write_welds_json,
    write_zipmap,
)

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


def _warn_if_needs_split(doc, path) -> None:
    """Cheap disconnected-groups check before rendering a master file."""
    if is_sheet_pcf(path):
        return  # sheets are single groups by construction
    root = find_project_root(path)
    config = load_config(root) if root else None
    distance = (config.split_distance if config and config.split_distance
                else default_split_distance(doc.units_coords))
    comps = doc.real_components()
    if not comps:
        return
    groups = ConnectivityGraph(comps, distance).connected_sets()
    if len(groups) > 1:
        print(f"WARNING: {path.name} separates into {len(groups)} drawings at "
              f"{distance:g} {doc.units_coords} -- run split_by_distance.py "
              "before rendering (sheets get _SHT_N names and their own CSVs)")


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
    parser.add_argument("--paper", choices=["tabloid", "tabloid-portrait", "a3", "letter", "a4"],
                        help="sheet size (default tabloid = 11x17)")
    parser.add_argument("--logo", metavar="PATH", help="company logo image")
    parser.add_argument("--project", help="PROJECT title-block field")
    parser.add_argument("--job", help="JOB title-block field")
    parser.add_argument("--drawing-no", help="DRAWING NO. override (default: file stem)")
    parser.add_argument("--revision", help="REV field (default 0)")
    parser.add_argument("--rev-desc", help="revision description shown beside REV (e.g. 'DRAFT FOR REVIEW')")
    parser.add_argument("--date", help="title-block date override (ISO YYYY-MM-DD or display string; default today)")
    parser.add_argument("--rev-row", action="append", metavar="NO|DESC|BY|DATE",
                        help="explicit revision table row; repeatable (replaces single REV note)")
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
    parser.add_argument("--hide-weld-summary", action="store_true",
                        help="hide the printed weld count only; BOM, marks and CSV stay unchanged")
    parser.add_argument("--peer", action="append", metavar="PATH",
                        help="extra .pcf files or directories to resolve "
                             "continuation callouts against, without "
                             "rendering them; repeatable. The files being "
                             "rendered always resolve against each other")
    parser.add_argument("--no-continuations", action="store_true",
                        help="skip the continuation callouts that name the "
                             "drawing the piping runs onto")
    parser.add_argument("--spool-key", metavar="KEY",
                        help="label the sheet's spools by this attribute and "
                             "declare welds between spools as field welds "
                             "(hybrid mode; the project's split_mode=hybrid "
                             "spool_key applies automatically)")
    parser.add_argument("--detect-ffw", action="store_true",
                        help="also derive field-fit welds at bare touching joints")
    parser.add_argument("--ffw-as-shop", action="store_true",
                        help="print FIELD_FIT (WF) welds as SW instead of FFW while leaving "
                             "FW as FW (does not disable --ffw-allow)")
    parser.add_argument("--ffw-allow", type=float, default=None, metavar="IN",
                        help="add IN inches to pipe cut length for each end at a FIELD_FIT "
                             "weld, tag FFW in the cut list, and add the FFW allowance note "
                             "(sheet leg dimensions stay true model lengths)")
    parser.add_argument("--sw-pullback", type=float, default=None, metavar="IN",
                        help="subtract IN inches from pipe cut length for each socket-weld "
                             "end (unless already FFW) and tag SW in the cut list")
    parser.add_argument("--jacket", metavar="JACKET.pcf",
                        help="jacket PCF (pipeline 0 only) overlaid as a shaded band with "
                             "tapered caps, filled olet wedges, trailing jacket BOM rows, "
                             "and olet centre-to-centre dimensions")
    parser.add_argument("--balloon-spread", type=float, metavar="FACTOR",
                        help="absolute balloon spacing factor (1.0 default, 0.4-3.0)")
    parser.add_argument("--spread-welds", action="count", default=0,
                        help="spread balloons further apart (x1.35 per use); saved to project.json")
    parser.add_argument("--pack-welds", action="count", default=0,
                        help="pack balloons closer together (/1.35 per use); saved to project.json")
    scale_group = parser.add_mutually_exclusive_group()
    scale_group.add_argument("--to-scale", action="store_true",
                             help="render true to scale (no NOT TO SCALE stamp, "
                                  "no visual length adjustment)")
    scale_group.add_argument("--not-to-scale", action="store_true",
                             help="force the schematic not-to-scale render "
                                  "(the default unless project.json disables it)")
    parser.add_argument("--nts-min-mm", type=float, metavar="MM",
                        help="minimum visual pipe/nipple length on the page "
                             "(not-to-scale mode, default 8)")
    parser.add_argument("--nts-max-mm", type=float, metavar="MM",
                        help="maximum visual pipe run length on the page "
                             "(not-to-scale mode, default 70)")
    parser.add_argument("--skew-deg", type=float, metavar="DEG",
                        help="visual skew of flat 45/135/225/315-degree runs, "
                             "which a strict isometric draws vertically on top "
                             "of the risers (default 10; 0 = strict isometric)")
    zipmap_group = parser.add_argument_group(
        "Zipmap JSON export (qcdatabase.ai)",
        "Opt-in production export of a self-contained zipmap_json 1.1 payload "
        "beside each rendered PDF (requires PyMuPDF / fitz).",
    )
    zipmap_group.add_argument(
        "--zipmap", action="store_true",
        help="emit <stem>.zipmap.json beside <stem>.pdf",
    )
    zipmap_group.add_argument(
        "--zipmap-schema-id", default=DEFAULT_ZIPMAP_SCHEMA_ID, metavar="ID",
        help=f"target MapItemSchema UUID/id for map_item_datasets[0].schema_id "
             f"(default: {DEFAULT_ZIPMAP_SCHEMA_ID!r})",
    )
    zipmap_group.add_argument(
        "--zipmap-dpi", type=int, default=DEFAULT_ZIPMAP_DPI, metavar="DPI",
        help=f"raster PNG DPI for the Zipmap display layer (default: {DEFAULT_ZIPMAP_DPI})",
    )
    zipmap_group.add_argument(
        "--zipmap-field-map", default=None, metavar="SPEC",
        help="optional JSON file or dst=src,dst2=src2 mapping for extra schema data keys",
    )
    zipmap_group.add_argument(
        "--zipmap-no-pdf", action="store_true",
        help="omit pdf_b64 (emit PNG-only Zipmap)",
    )
    add_render_style_flags(parser)
    args = parser.parse_args(argv)

    zipmap_field_map: dict[str, str] | None = None
    if args.zipmap:
        if args.zipmap_dpi <= 0:
            parser.error("--zipmap-dpi must be a positive integer")
        try:
            zipmap_field_map = parse_field_map(args.zipmap_field_map)
        except ValueError as exc:
            parser.error(f"--zipmap-field-map: {exc}")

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
        "rev_desc": args.rev_desc,
        "date": args.date,
        "rev_rows": args.rev_row,
        "requirements": args.requirement,
        "notes": args.note,
        "properties": parse_properties(args.properties),
        "show_dimensions": False if args.no_dims else None,
        "show_weld_summary": False if args.hide_weld_summary else None,
        "detect_ffw": True if args.detect_ffw else None,
        "ffw_as_shop": True if args.ffw_as_shop else None,
        "ffw_allow_in": args.ffw_allow,
        "sw_pullback_in": args.sw_pullback,
        "jacket_path": args.jacket,
        "spool_key": args.spool_key.strip().upper() if args.spool_key else None,
        "balloon_spread": balloon_spread,
        "not_to_scale": (False if args.to_scale
                         else True if args.not_to_scale else None),
        "nts_min_mm": args.nts_min_mm,
        "nts_max_mm": args.nts_max_mm,
        "skew_deg": args.skew_deg,
    }
    overrides = {k: v for k, v in overrides.items() if v is not None}
    overrides.update(render_style_overrides(args))

    out_dir = Path(args.out_dir) if args.out_dir else None
    loaded = [(path, load_or_exit(path)) for path in files]
    for path, doc in loaded:
        _warn_if_needs_split(doc, path)

    # Continuation callouts name the drawing the piping runs onto, so they
    # are resolved across every file in this invocation plus any --peer
    # sheets. Rendering one sheet on its own therefore says nothing about its
    # neighbours: render the set together (which is what a glob does), or
    # name the neighbours with --peer.
    cont_map: dict[str, list] = {}
    if not args.no_continuations:
        peers = [(p.stem, load_or_exit(p))
                 for p in (collect_pcf_files(args.peer) if args.peer else [])
                 if p not in files]
        cont_map = build_continuation_map(
            [(path.stem, doc) for path, doc in loaded] + peers)

    for path, doc in loaded:
        per_file = dict(overrides)
        per_file["continuations"] = cont_map.get(path.stem, [])
        try:
            result, (pdf_path, csv_path, dims_path, bom_path, cuts_path) = render_artifacts(
                doc, path, per_file, out_dir
            )
        except ValueError as exc:
            parser.error(f"{path.name}: {exc}")
        print(f"{path.name}:")
        print(f"  drawing  {pdf_path}")
        print(f"  welds    {csv_path} ({len(result.welds)} welds)")
        print(f"  bom      {bom_path} ({len(result.bom)} rows)")
        print(f"  cuts     {cuts_path} ({len(result.cut_pieces)} pieces)")
        print(f"  dims     {dims_path} "
              f"({sum(1 for d in result.dimensions if not d.suppressed)} shown)")
        if args.emit_welds:
            resolved_w_opts = resolve_render_options(path, per_file)
            wjson_path = write_welds_json(
                result,
                welds_json_path(pdf_path),
                doc=doc,
                options=resolved_w_opts,
            )
            print(f"  wjson    {wjson_path} ({len(result.welds)} welds)")
        if args.emit_distractors:
            dist_path = write_distractors_json(result, distractors_json_path(pdf_path))
            print(f"  distract {dist_path} ({len(result.distractors)} distractors, "
                  f"{len(result.flange_tieins)} flange_tieins)")
        if args.zipmap:
            resolved_opts = resolve_render_options(path, per_file)
            if not resolved_opts.drawing_no:
                resolved_opts.drawing_no = path.stem
            try:
                zm_doc = build_zipmap_document(
                    pdf_path,
                    result,
                    doc,
                    options=resolved_opts,
                    schema_id=args.zipmap_schema_id,
                    dpi=args.zipmap_dpi,
                    embed_pdf=not args.zipmap_no_pdf,
                    field_map=zipmap_field_map,
                    include_distractors=bool(args.emit_distractors),
                )
            except (ValueError, RuntimeError) as exc:
                parser.error(f"{path.name}: {exc}")
            zm_path = write_zipmap(zm_doc, pdf_path.with_suffix(".zipmap.json"))
            n_items = len(zm_doc["map_item_datasets"][0]["map_items"])
            img = zm_doc["image"]
            print(f"  zipmap   {zm_path} ({n_items} items, {img['width']}x{img['height']}px)")
        for cont in result.continuations:
            how = "drawing" if cont.resolved else "PCF reference (unresolved)"
            print(f"  cont.    {cont.label} -- {how}")
        for warning in result.warnings:
            print(f"  WARNING: {warning}")

    # Drawings are what a user asks to be "sent over", so the batch
    # renderer says plainly where they live and refuses to let a stray
    # archive in the workspace go unremarked.
    print_workspace_guard(find_project_root(files[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
