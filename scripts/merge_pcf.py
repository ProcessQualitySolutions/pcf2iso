"""Merge PCF files into one, with adjacency warnings. Sources untouched.

Pipelines are concatenated, the MATERIALS sections are reconciled (an
ITEM-CODE that means something different in another file is renumbered and
every affected component is rewritten to match), and each incoming model is
checked for adjacency against the growing merged model. Merging piping that
does not touch is allowed -- you get a NOT ADJACENT warning with the actual
gap distance so nothing disconnects silently.

Files with different UNITS-CO-ORDS refuse to merge (convert first).

The merged file lands in the project's working/ folder (or --out-dir) and
is rendered immediately.

Examples:
    python merge_pcf.py shop_a.pcf shop_b.pcf -o line12_full
    python merge_pcf.py job/working/part*.pcf -o rejoined --no-render
"""

from __future__ import annotations

import argparse
from pathlib import Path

from _common import collect_pcf_files, load_or_exit, render_artifacts

from pcf import (  # noqa: E402
    MergeError,
    archive_file,
    find_project_root,
    log_to_wiki,
    merge_documents,
    save,
    working_dir_for,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files (2+) or a directory")
    parser.add_argument("-o", "--output", required=True, metavar="STEM",
                        help="output file stem (no extension)")
    parser.add_argument("--out-dir", metavar="DIR",
                        help="output folder (default: project working/)")
    parser.add_argument("--no-render", action="store_true",
                        help="write the merged PCF without rendering")
    args = parser.parse_args(argv)

    files = collect_pcf_files(args.paths)
    if len(files) < 2:
        raise SystemExit("need at least two .pcf files to merge")

    docs = [load_or_exit(path) for path in files]
    try:
        result = merge_documents(docs)
    except MergeError as exc:
        raise SystemExit(f"merge refused: {exc}")

    for warning in result.warnings:
        print(f"WARNING: {warning}")
    for source, remap in result.item_code_remaps.items():
        pairs = ", ".join(f"{old}->{new}" for old, new in remap.items())
        print(f"item codes renumbered in {source}: {pairs}")

    out_dir = Path(args.out_dir) if args.out_dir else working_dir_for(files[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{args.output}.pcf"
    if target.exists():
        archived = archive_file(target)
        print(f"archived previous {target.name} -> {archived}")
    save(result.document, target)
    print(f"wrote {target} ({len(result.document.real_components())} components, "
          f"{len(result.document.pipelines)} pipelines)")

    root = find_project_root(files[0])
    if root is not None:
        log_to_wiki(root, f"merged {', '.join(f'`{f.name}`' for f in files)} "
                          f"-> `{target.name}`"
                          + (" with adjacency warnings" if result.warnings else ""))

    if not args.no_render:
        merged_doc = load_or_exit(target)
        render_result, paths = render_artifacts(merged_doc, target, {})
        print(f"rendered {paths[0].name} ({len(render_result.welds)} welds)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
