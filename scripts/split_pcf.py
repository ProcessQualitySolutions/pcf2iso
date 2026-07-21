"""Split a PCF into parts at user-chosen points. Sources are never touched.

A split point can be:
  --at "x,y,z"     a coordinate (native units) on a joint between two
                   components, or anywhere along a pipe (the pipe is cut
                   into two pieces with new END-POINTs at that spot)
  --at weld:N      weld number N as reported by pcf_info.py / the drawing

Every part is written to the project's working/ folder (or --out-dir) as
<stem>_SHT_1.pcf, _SHT_2.pcf, ... and immediately rendered so the drawing,
weld CSV, and dims sidecar are born in sync. The _SHT_N suffix marks a
DERIVED split sheet: excluded from the source audit (check_source.py), and
all CSV exports/uploads must come from the sheets, never the master file.
Use --names to control part stems (e.g. shop/field). Sources are read-only;
re-running overwrites previous parts only after archiving them.

Examples:
    python split_pcf.py job/source/line12.pcf --at weld:7
    python split_pcf.py big.pcf --at "1181.89,-935.16,9.95" --names shop,field
"""

from __future__ import annotations

import argparse
from pathlib import Path

from _common import collect_pcf_files, load_or_exit, render_artifacts

from pcf import (  # noqa: E402
    archive_file,
    derive_welds,
    find_project_root,
    log_to_wiki,
    save,
    split_document,
    working_dir_for,
)


def _parse_cut(spec: str, doc) -> tuple[float, float, float]:
    if spec.lower().startswith("weld:"):
        number = int(spec.split(":", 1)[1])
        welds = derive_welds(doc)
        for weld in welds:
            if weld.number == number:
                return weld.xyz
        raise SystemExit(f"weld {number} not found (file has {len(welds)} welds; "
                         "run pcf_info.py or check the rendered drawing)")
    try:
        x, y, z = (float(v) for v in spec.replace(" ", "").split(","))
        return (x, y, z)
    except ValueError:
        raise SystemExit(f"bad --at value: {spec!r} (use \"x,y,z\" or weld:N)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", help="the .pcf file to split")
    parser.add_argument("--at", action="append", required=True, metavar="POINT",
                        help='"x,y,z" or weld:N; repeatable')
    parser.add_argument("--names", metavar="A,B,...",
                        help="part stems instead of _part1/_part2")
    parser.add_argument("--out-dir", metavar="DIR",
                        help="output folder (default: project working/)")
    parser.add_argument("--no-render", action="store_true",
                        help="write the parts without rendering drawings")
    args = parser.parse_args(argv)

    source = collect_pcf_files([args.path])[0]
    doc = load_or_exit(source)
    cuts = [_parse_cut(spec, doc) for spec in args.at]

    result = split_document(doc, cuts)
    for note in result.notes:
        print(note)

    out_dir = Path(args.out_dir) if args.out_dir else working_dir_for(source)
    out_dir.mkdir(parents=True, exist_ok=True)

    names = args.names.split(",") if args.names else None
    if names and len(names) != len(result.parts):
        raise SystemExit(f"--names gave {len(names)} names but the split "
                         f"produced {len(result.parts)} parts")

    written = []
    for n, part in enumerate(result.parts, start=1):
        stem = names[n - 1].strip() if names else f"{source.stem}_SHT_{n}"
        target = out_dir / f"{stem}.pcf"
        if target.exists():
            archived = archive_file(target)
            print(f"archived previous {target.name} -> {archived}")
        save(part, target)
        written.append(target)
        comps = len(part.real_components())
        print(f"wrote {target} ({comps} components)")

    root = find_project_root(source)
    if root is not None:
        log_to_wiki(root, f"split `{source.name}` at {len(cuts)} point(s) into "
                          + ", ".join(f"`{w.name}`" for w in written))

    if not args.no_render:
        for target in written:
            part_doc = load_or_exit(target)
            render_result, paths = render_artifacts(part_doc, target, {})
            print(f"rendered {paths[0].name} ({len(render_result.welds)} welds)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
