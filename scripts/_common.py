"""Shared helpers for the pcf skill scripts.

Every script bootstraps the bundled library from src/ (no install needed)
and funnels artifact generation through render_artifacts() so a PCF is
never written without its derived drawing, weld CSV, and dims sidecar
staying in sync.

The workspace guard (workspace_guard / print_workspace_guard) lives here
too: every script that touches a workspace scans it for stray archives and
prints what the deliverable actually is, so "zips are transport, never a
deliverable" is a mechanical check and not just a rule in the spec.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from pcf import (  # noqa: E402
    ZIP_RULE,
    PcfDocument,
    RenderOptions,
    drawings_dir_for,
    find_project_root,
    find_stray_archives,
    load,
    load_config,
    log_to_wiki,
    resolve_src_dir,
)

UNPACK_SCRIPT = Path(__file__).resolve().parent / "unpack_workspace.py"


def workspace_guard(root: Path | None, src_dir: Path | None = None) -> list[Path]:
    """Stray archives in the workspace tree and its CAD src folder.

    Called by every script that finishes a job. Finding nothing is the
    normal case and costs one directory walk; finding something means a
    zip was handed over (or left behind) instead of the folder tree.
    """
    if root is None:
        return []
    if src_dir is None:
        try:
            src_dir = resolve_src_dir(root)
        except Exception:
            src_dir = None
    return find_stray_archives(root, src_dir)


def print_workspace_guard(root: Path | None, src_dir: Path | None = None,
                          deliverable: bool = True,
                          strays: list[Path] | None = None) -> list[Path]:
    """workspace_guard(), printed: a loud defect banner per stray archive
    plus the reminder of what the deliverable is. Returns the strays.

    Pass `strays` when the caller has already scanned, so a big CAD folder
    is walked once per run rather than once per report.
    """
    if strays is None:
        strays = workspace_guard(root, src_dir)
    if strays:
        bar = "!" * 68
        print(bar)
        print(f"!! ARCHIVE FOUND -- {ZIP_RULE}.")
        for path in strays:
            print(f"!!   {path}")
        print(f'!! Unpack:  python "{UNPACK_SCRIPT}" "{strays[0]}" --delete-zip')
        print("!! Then hand the user the folder path below -- never the archive.")
        print(bar)
    if deliverable and root is not None:
        # Absolute: this line is meant to be handed to the user verbatim,
        # and "deliverable: smoke" is not a path anyone can open.
        print(f"deliverable: {Path(root).resolve()}")
        print("  (this folder tree, written in place -- do not zip it, do not "
              "offer a zip; give the user this path)")
    return strays


def parse_properties(pairs: list[str] | None) -> dict[str, str] | None:
    """Turn repeated KEY=VALUE flags into an ordered dict (None if unused)."""
    if not pairs:
        return None
    out: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise SystemExit(f"--property expects KEY=VALUE, got: {pair!r}")
        out[key.strip()] = value.strip()
    return out


def collect_pcf_files(args: list[str]) -> list[Path]:
    """Expand file and directory arguments into a sorted list of .pcf files."""
    out: list[Path] = []
    for arg in args:
        path = Path(arg)
        if path.is_dir():
            out.extend(sorted(path.glob("*.pcf")))
        elif path.is_file():
            out.append(path)
        else:
            raise SystemExit(f"not found: {arg}")
    if not out:
        raise SystemExit("no .pcf files found")
    return out


def _line_weight_scale(value: str) -> float:
    scale = float(value)
    if not 0.50 <= scale <= 1.25:
        raise argparse.ArgumentTypeError("must be between 0.50 and 1.25")
    return scale


def _drawing_scale(value: str) -> float:
    scale = float(value)
    if not 0.8 <= scale <= 1.25:
        raise argparse.ArgumentTypeError("must be between 0.8 and 1.25")
    return scale


def add_render_style_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--line-weight-scale", type=_line_weight_scale, metavar="FACTOR",
                        help="drawing stroke multiplier, 0.50–1.25 (default 1.0)")
    parser.add_argument("--dimension-font-scale", type=_drawing_scale, metavar="FACTOR",
                        help="dimension text multiplier, 0.8–1.25 (default 1.0)")
    parser.add_argument("--group-cuts-by-length", action="store_true", default=None,
                        help="group interchangeable cut pieces and show quantities")
    parser.add_argument("--dimension-style", choices=("auto", "leader"),
                        help="auto (default) or favor leadered dimensions; very short "
                             "spans still use outside arrows")
    parser.add_argument("--sheet-theme", choices=("classic", "isogen", "refinery_ta", "euro_grid", "simplified_redliner", "hand_drawn_grid"),
                        help="sheet layout theme: classic (default), isogen, refinery_ta, euro_grid, simplified_redliner, or hand_drawn_grid")
    parser.add_argument("--bom-side", choices=("right", "left"),
                        help="BOM panel side: right (default) or left")
    parser.add_argument("--ink-color", choices=("black", "red", "crimson"),
                        help="primary drawing ink color: black (default), red, or crimson")
    parser.add_argument("--color-cad-layers", action="store_true", default=None,
                        help="multi-color CAD layers (red piping, teal dimensions, black BOM)")
    parser.add_argument("--weld-mark-style", choices=("default", "small_dot", "tick", "square", "x_mark"),
                        help="weld symbol style: default, small_dot, tick, square, or x_mark")
    parser.add_argument("--hide-cut-table", action="store_true", default=None,
                        help="omit the cut list table from the BOM panel")
    parser.add_argument("--heavy-dim-arrows", action="store_true", default=None,
                        help="use solid filled dimension arrowheads and add offset stacked dimension chains")

    # Dedicated simulation/degradation namespace. Legacy aliases remain accepted
    # (suppressed from --help) so existing benchmark/training scripts never break.
    sim = parser.add_argument_group(
        "Synthetic training / benchmark simulation (DO NOT use on production shop drawings)",
        "Intentionally adds non-PCF visual degradations, synthetic distractors, or "
        "viewport perturbations for ML training/benchmark datasets only. "
        "Production agents must NOT pass --sim-* flags.",
    )
    sim.add_argument("--sim-blank-bom", dest="blank_bom", action="store_true", default=None,
                     help="render an empty/blank BOM table (web-redliner simulation)")
    sim.add_argument("--blank-bom", dest="blank_bom", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-flow-arrows", dest="add_flow_arrows", action="store_true", default=None,
                     help="add synthetic inline flow-direction arrows on straight pipes when no native PCF flow exists")
    sim.add_argument("--add-flow-arrows", dest="add_flow_arrows", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-continuations", dest="add_continuations", action="store_true", default=None,
                     help="add synthetic dashed continuation stubs, phantom elbows, and break squiggles at open ends")
    sim.add_argument("--add-continuations", dest="add_continuations", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-pipe-supports", dest="add_pipe_supports", action="store_true", default=None,
                     help="add synthetic non-weld pipe-support (SS/GS/AS/HGR) symbols along straight runs")
    sim.add_argument("--add-pipe-supports", dest="add_pipe_supports", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-insulation", dest="add_insulation", action="store_true", default=None,
                     help="add synthetic parallel dashed insulation envelope lines straddling pipe runs")
    sim.add_argument("--add-insulation", dest="add_insulation", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-offset-triangles", dest="add_offset_triangles", action="store_true", default=None,
                     help="add synthetic diagonally hatched 45-deg offset triangles alongside pipe runs")
    sim.add_argument("--add-offset-triangles", dest="add_offset_triangles", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-clutter", dest="add_clutter", action="store_true", default=None,
                     help="add synthetic pipe-support, continuation, and revision callout annotations")
    sim.add_argument("--add-clutter", dest="add_clutter", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-distractors", dest="add_distractors", action="store_true", default=None,
                     help="add synthetic 2D structural detail, inline legend, highlighter, and IFC stamp distractors")
    sim.add_argument("--add-distractors", dest="add_distractors", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-redlines", dest="add_redlines", action="store_true", default=None,
                     help="add synthetic engineering RFI redline callouts")
    sim.add_argument("--add-redlines", dest="add_redlines", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-iso-grid", dest="show_iso_grid", action="store_true", default=None,
                     help="draw faint isometric grid lines behind piping to simulate grid paper")
    sim.add_argument("--show-iso-grid", dest="show_iso_grid", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-hide-weld-symbols", dest="hide_weld_symbols", action="store_true", default=None,
                     help="omit drawn weld marks on the PDF while still recording _welds.csv coordinates")
    sim.add_argument("--hide-weld-symbols", dest="hide_weld_symbols", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--degrade-no-weld-dots", dest="degrade_no_weld_dots", action="store_true", default=None,
                     help="hide BOTH BW weld dots AND SW socket ticks/brackets while preserving ground-truth weld coordinates")
    sim.add_argument("--sim-no-weld-dots", dest="degrade_no_weld_dots", action="store_true", default=None,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-spool-scale", dest="spool_scale", type=float, metavar="FACTOR",
                     help="scale piping spool within the drawing viewport, 0.50-1.05 (default 1.0)")
    sim.add_argument("--spool-scale", dest="spool_scale", type=float, metavar="FACTOR",
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-spool-offset-x", dest="spool_offset_x", type=float, metavar="FRAC",
                     help="horizontal viewport shift fraction, -0.25..0.25 (default 0.0)")
    sim.add_argument("--spool-offset-x", dest="spool_offset_x", type=float, metavar="FRAC",
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-spool-offset-y", dest="spool_offset_y", type=float, metavar="FRAC",
                     help="vertical viewport shift fraction, -0.25..0.25 (default 0.0)")
    sim.add_argument("--spool-offset-y", dest="spool_offset_y", type=float, metavar="FRAC",
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-weld-gaps", dest="add_weld_gaps", action="store_true", default=None,
                     help="draw explicit 1/8\" / 3/32\" / 3mm butt-weld root gap breaks and dimension callouts (preserving 1 weld per gap)")

    sim.add_argument("--sim-sw-style", dest="sw_style",
                     choices=("classic", "isogen_cup", "ticks", "dotless"), default=None,
                     help="socket-weld symbol style: classic (default), isogen_cup, ticks, or dotless")

    sim.add_argument("--sim-tiein-flange-style", dest="tiein_flange_style",
                     choices=("default", "thin_bar_dotless", "mustang_bolted", "mustang_cone"), default=None,
                     help="tie-in / bolted flange style: default, thin_bar_dotless, mustang_bolted, or mustang_cone")

    sim.add_argument("--sim-emit-distractors", dest="emit_distractors", action="store_true", default=False,
                     help="write <stem>_distractors.json with exact rendered non-weld distractor & flange tie-in coordinates")
    sim.add_argument("--emit-distractors", dest="emit_distractors", action="store_true", default=False,
                     help=argparse.SUPPRESS)

    sim.add_argument("--emit-welds", dest="emit_welds", action="store_true", default=False,
                     help="write <stem>_welds.json with exact ground-truth weld coordinates and metadata")
    sim.add_argument("--sim-emit-welds", dest="emit_welds", action="store_true", default=False,
                     help=argparse.SUPPRESS)

    sim.add_argument("--sim-thin-pipe", dest="thin_pipe", action="store_true", default=None,
                     help="render main process pipe strokes with thinner CAD line width (~0.25-0.32 mm)")

    sim.add_argument("--sim-font-style", dest="font_style",
                     choices=("helvetica", "shx_cad", "hand_draft", "condensed"), default=None,
                     help="CAD lettering style: helvetica (default), shx_cad, hand_draft, or condensed")

    sim.add_argument("--sim-hand-x-welds", dest="hand_x_welds", action="store_true", default=None,
                     help="render each weld joint as a hand-drawn jittered X crossing the pipe centerline")

    sim.add_argument("--sim-pipe-item-boxes", dest="add_pipe_item_boxes", action="store_true", default=None,
                     help="place 2-4 small square pipe item-number callout boxes ([1], [2], [3]) on straight pipe runs (0 welds)")

    sim.add_argument("--sim-detail-inset", dest="add_detail_inset", action="store_true", default=None,
                     help="draw a miniature orthographic structural support detail box in a clear corner/margin (0 welds)")

    sim.add_argument("--sim-mixed-stroke-redline", dest="mixed_stroke_redline", action="store_true", default=None,
                     help="redlined CAD stroke contrast: red (#b81818) main pipe/dims with 1-2 contrasting black fittings (or vice versa)")

    sim.add_argument("--sim-welded-supports", dest="welded_supports",
                     choices=("none", "pipe_shoe", "welded_shoe", "trunnion"), default="none",
                     help="place 1-2 welded pipe supports with BOM line and ground-truth FW shop weld entries (default: none)")

    sim.add_argument("--sim-bolted-supports", dest="bolted_supports",
                     choices=("none", "bolt_shoe", "ubolt", "clamp", "guide"), default="none",
                     help="place 1-3 non-welded supports with BOM line and 0 welds (default: none)")


def render_style_overrides(args: argparse.Namespace) -> dict:
    keys = ("line_weight_scale", "dimension_font_scale", "dimension_style",
            "group_cuts_by_length", "sheet_theme", "bom_side", "ink_color",
            "color_cad_layers", "weld_mark_style", "add_clutter",
            "add_pipe_supports", "add_flow_arrows", "add_continuations",
            "add_insulation", "add_offset_triangles", "heavy_dim_arrows", "blank_bom",
            "add_distractors", "add_redlines",
            "show_iso_grid", "hide_weld_symbols", "degrade_no_weld_dots",
            "add_weld_gaps", "sw_style", "tiein_flange_style", "thin_pipe", "font_style",
            "hand_x_welds", "add_pipe_item_boxes", "add_detail_inset",
            "mixed_stroke_redline", "welded_supports", "bolted_supports",
            "spool_scale", "spool_offset_x", "spool_offset_y")
    out = {key: getattr(args, key) for key in keys if getattr(args, key, None) is not None}
    if getattr(args, "hide_cut_table", None):
        out["show_cut_table"] = False
    return out


def resolve_render_options(pcf_path: Path, cli_overrides: dict) -> RenderOptions:
    """Project config (project.json up the tree) + CLI overrides."""
    root = find_project_root(pcf_path)
    config = load_config(root) if root else None
    if config is not None:
        return config.render_options(**cli_overrides)
    options = RenderOptions()
    for key, value in cli_overrides.items():
        if value is not None and hasattr(options, key):
            setattr(options, key, value)
    return options


def welds_csv_path(pdf_path: Path) -> Path:
    return pdf_path.with_name(pdf_path.stem + "_welds.csv")


def bom_csv_path(pdf_path: Path) -> Path:
    return pdf_path.with_name(pdf_path.stem + "_bom.csv")


def cuts_csv_path(pdf_path: Path) -> Path:
    return pdf_path.with_name(pdf_path.stem + "_cuts.csv")


def distractors_json_path(pdf_path: Path) -> Path:
    return pdf_path.with_name(pdf_path.stem + "_distractors.json")


def welds_json_path(pdf_path: Path) -> Path:
    return pdf_path.with_name(pdf_path.stem + "_welds.json")


def write_welds_csv(result, path: Path) -> Path:
    # map_item_id is left empty here: the render owns no weld identity. It is
    # stamped later by record_tracking_welds.py (pull-back from the tracking
    # system) and carried across revisions by reconcile_welds.py.
    fields = [
        "weld_number", "label", "joint", "nps", "x_mm", "y_mm",
        "page_width_mm", "page_height_mm",
        "world_x", "world_y", "world_z", "pipeline", "description", "uci",
        "neighbors", "spool", "notes", "map_item_id",
    ]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for weld in result.welds:
            writer.writerow([
                weld.number, weld.label, weld.joint or "", weld.nps,
                weld.x_mm, weld.y_mm,
                result.page_width_mm, result.page_height_mm,
                weld.world_x, weld.world_y, weld.world_z,
                weld.pipeline, weld.description or "", weld.uci,
                weld.neighbors, weld.spool, weld.notes, "",
            ])
    return path


def read_welds_csv(path: Path) -> tuple[list[str], list[dict]]:
    """Read a _welds.csv into (fieldnames, rows) preserving column order."""
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fields = list(reader.fieldnames or [])
    if not rows:
        raise SystemExit(f"{path} has no weld rows")
    return fields, rows


def write_welds_rows(path: Path, fields: list[str], rows: list[dict]) -> Path:
    """Rewrite a _welds.csv from rows, guaranteeing a map_item_id column."""
    from pcf import MAP_ITEM_ID_COLUMN

    out_fields = list(fields)
    if MAP_ITEM_ID_COLUMN not in out_fields:
        out_fields.append(MAP_ITEM_ID_COLUMN)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=out_fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in out_fields})
    return path


def write_bom_csv(result, doc, path: Path) -> Path:
    """Dump the bill of materials, mirroring the on-sheet BOM panel."""
    from pcf import format_feet_inches

    fields = ["item", "description", "nps", "class", "qty", "length_text",
              "length_in", "weight", "ucis"]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for line in result.bom:
            length_text = (format_feet_inches(line.length_in)
                           if line.cls == "PIPE" else "")
            writer.writerow([
                line.item, line.description, line.nps, line.cls, line.qty,
                length_text, round(line.length_in, 3), round(line.weight, 3),
                line.ucis,
            ])
    return path


def write_cuts_csv(result, doc, path: Path) -> Path:
    """Dump the cut list (longest first), one row per fabricated pipe piece."""
    units = doc.units_coords
    fields = ["cut", "item_code", "description", "spool", "pipeline", "nps",
              "cut_length", "cut_length_text", "raw_length", "length_source",
              "direction", "end1_connection", "end1_tag", "end1_joins", "end1_weld_gap",
              "end2_connection", "end2_tag", "end2_joins", "end2_weld_gap", "uci"]
    labels = result.drawing_cut_labels
    if labels is not None:
        fields.append("drawing_cut")
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for piece in sorted(result.cut_pieces, key=lambda p: -p.cut_length):
            e1, e2 = piece.end1_info, piece.end2_info
            row = [
                piece.label, piece.item_code or "", piece.description or "",
                piece.spool or "", piece.pipeline, piece.nps,
                round(piece.cut_length, 4), piece.cut_length_text(units),
                round(piece.raw_length, 4), piece.length_source, piece.direction,
                e1.connection if e1 else "", e1.end_tag if e1 else "",
                e1.adjacent if e1 else "",
                e1.weld_gap if e1 and e1.weld_gap is not None else "",
                e2.connection if e2 else "", e2.end_tag if e2 else "",
                e2.adjacent if e2 else "",
                e2.weld_gap if e2 and e2.weld_gap is not None else "",
                piece.uci or "",
            ]
            if labels is not None:
                row.append(labels.get(piece.comp_index, piece.label))
            writer.writerow(row)
    return path


def render_artifacts(
    doc: PcfDocument,
    pcf_path: Path,
    cli_overrides: dict,
    out_dir: Path | None = None,
) -> tuple:
    """Render a PCF to PDF + welds CSV + dims sidecar. Returns (result, paths)."""
    from pcf import render_pdf, sidecar_path, write_sidecar

    target_dir = out_dir if out_dir is not None else drawings_dir_for(pcf_path)
    target_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = target_dir / (pcf_path.stem + ".pdf")

    options = resolve_render_options(pcf_path, cli_overrides)
    if not options.drawing_no:
        # The sheet's own name, which is what the continuation callouts on
        # its neighbours print. Without this a split sheet went out with an
        # empty DRAWING NO. -- the parts are rendered from memory, so there
        # is no source_path for the title block to fall back on -- and a
        # "CONT ON <sheet>" callout had nothing on the sheet to match.
        options.drawing_no = pcf_path.stem
    dims_file = sidecar_path(pdf_path)
    if dims_file.is_file():
        options.dims_sidecar = str(dims_file)

    result = render_pdf(doc, pdf_path, options)
    csv_path = write_welds_csv(result, welds_csv_path(pdf_path))
    bom_path = write_bom_csv(result, doc, bom_csv_path(pdf_path))
    cuts_path = write_cuts_csv(result, doc, cuts_csv_path(pdf_path))
    write_sidecar(dims_file, result.dimensions, doc.units_coords)

    root = find_project_root(pcf_path)
    if root is not None:
        note = (f"rendered `{pcf_path.name}` -> `{pdf_path.name}` "
                f"({len(result.welds)} welds, {len(result.bom)} BOM rows, "
                f"{len(result.cut_pieces)} cut pieces captured)")
        if result.bom_truncated or result.cut_truncated:
            note += " -- WARNING: table overflow, sheet should be split"
        log_to_wiki(root, note)
    return result, (pdf_path, csv_path, dims_file, bom_path, cuts_path)


def load_or_exit(path: Path):
    try:
        return load(path)
    except Exception as exc:
        raise SystemExit(f"failed to parse {path}: {exc}")
