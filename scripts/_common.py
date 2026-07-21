"""Shared helpers for the pcf skill scripts.

Every script bootstraps the bundled library from src/ (no install needed)
and funnels artifact generation through render_artifacts() so a PCF is
never written without its derived drawing, weld CSV, and dims sidecar
staying in sync.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from pcf import (  # noqa: E402
    PcfDocument,
    RenderOptions,
    drawings_dir_for,
    find_project_root,
    load,
    load_config,
    log_to_wiki,
)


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


def write_welds_csv(result, path: Path) -> Path:
    # map_item_id is left empty here: the render owns no weld identity. It is
    # stamped later by record_tracking_welds.py (pull-back from the tracking
    # system) and carried across revisions by reconcile_welds.py.
    fields = [
        "weld_number", "label", "joint", "nps", "x_mm", "y_mm",
        "page_width_mm", "page_height_mm",
        "world_x", "world_y", "world_z", "pipeline", "description", "uci",
        "neighbors", "map_item_id",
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
                weld.neighbors, "",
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
              "direction", "end1_connection", "end1_joins", "end1_weld_gap",
              "end2_connection", "end2_joins", "end2_weld_gap", "uci"]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for piece in sorted(result.cut_pieces, key=lambda p: -p.cut_length):
            e1, e2 = piece.end1_info, piece.end2_info
            writer.writerow([
                piece.label, piece.item_code or "", piece.description or "",
                piece.spool or "", piece.pipeline, piece.nps,
                round(piece.cut_length, 4), piece.cut_length_text(units),
                round(piece.raw_length, 4), piece.length_source, piece.direction,
                e1.connection if e1 else "", e1.adjacent if e1 else "",
                e1.weld_gap if e1 and e1.weld_gap is not None else "",
                e2.connection if e2 else "", e2.adjacent if e2 else "",
                e2.weld_gap if e2 and e2.weld_gap is not None else "",
                piece.uci or "",
            ])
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
