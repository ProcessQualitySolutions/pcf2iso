"""Restore a workspace delivered as a zip back into its real folder tree.

Zips are transport, never a deliverable. When a sandboxed session (no
direct filesystem access) has to hand a workspace back as a single
download, the result is a zip of project.json + wiki.md + source/ +
working/ + drawings/ sitting where the folder tree belongs. This script
turns that zip back into the workspace the specs describe -- safely, and
following the archive-don't-delete rule:

  - existing files that are byte-identical to the zipped copy are skipped
  - existing files that differ are moved to a sibling archive/ folder
    (numbered suffix, never deleted) before the zipped copy is written
  - entries with absolute paths or ".." are refused (zip-slip guard)
  - a single wrapping top-level folder inside the zip is stripped

Destination defaults follow init_project.py's placement: if the zip sits
inside an existing workspace root (project.json beside it) the tree merges
in place; otherwise it unpacks to <zip-folder>/pcf2isometric/. Pass
--dest to override. --delete-zip removes the transport zip once the tree
is verified on disk.

Examples:
    python unpack_workspace.py job_outputs.zip
    python unpack_workspace.py job_outputs.zip --dest C:/jobs/4711/iso
    python unpack_workspace.py job_outputs.zip --delete-zip --json
"""

from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path, PurePosixPath

import _common  # noqa: F401  (bootstraps the bundled src/ onto sys.path)

from pcf import archive_file, log_to_wiki  # noqa: E402

WORKSPACE_MARKERS = {"project.json", "wiki.md", "source", "working", "drawings"}


def _clean_entries(zf: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """Validate entry paths, strip a single wrapping folder if present."""
    entries = []
    for info in zf.infolist():
        raw = info.filename.replace("\\", "/")
        pure = PurePosixPath(raw)
        if pure.is_absolute() or ".." in pure.parts or (
                pure.parts and ":" in pure.parts[0]):
            raise SystemExit(f"unsafe path in zip, refusing: {info.filename!r}")
        if not pure.parts:
            continue
        entries.append((info, pure))
    if not entries:
        raise SystemExit("zip is empty")

    roots = {pure.parts[0] for _info, pure in entries}
    if len(roots) == 1 and not roots & WORKSPACE_MARKERS:
        # everything wrapped in one folder (e.g. pcf2isometric/...) -- strip it
        stripped = []
        for info, pure in entries:
            inner = PurePosixPath(*pure.parts[1:])
            if inner.parts:
                stripped.append((info, inner))
        entries = stripped
    return entries


def _looks_like_workspace(entries) -> bool:
    return any(pure.parts[0] in WORKSPACE_MARKERS for _info, pure in entries)


def _default_dest(zip_path: Path) -> Path:
    folder = zip_path.resolve().parent
    if (folder / "project.json").is_file():
        return folder  # dropped inside an existing workspace root: merge
    return folder / "pcf2isometric"


def unpack(zip_path: Path, dest: Path) -> dict:
    with zipfile.ZipFile(zip_path) as zf:
        entries = _clean_entries(zf)
        if not _looks_like_workspace(entries):
            raise SystemExit(
                f"{zip_path.name} does not look like a workspace zip (no "
                "project.json / source / working / drawings at its root)")
        written = skipped = archived = 0
        for info, pure in entries:
            target = dest.joinpath(*pure.parts)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            data = zf.read(info)
            if target.is_file():
                if target.read_bytes() == data:
                    skipped += 1
                    continue
                archive_file(target)
                archived += 1
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            written += 1
    return {"zip": str(zip_path), "dest": str(dest), "written": written,
            "identical_skipped": skipped, "archived": archived}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("zips", nargs="+", help="workspace .zip file(s)")
    parser.add_argument("--dest", metavar="DIR",
                        help="workspace root to unpack into (default: the "
                             "zip's own folder if a project.json is already "
                             "there, else <zip-folder>/pcf2isometric)")
    parser.add_argument("--delete-zip", action="store_true",
                        help="remove the transport zip after a successful "
                             "unpack")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="machine-readable output")
    args = parser.parse_args(argv)

    reports = []
    for name in args.zips:
        zip_path = Path(name)
        if not zip_path.is_file():
            raise SystemExit(f"not found: {name}")
        dest = Path(args.dest) if args.dest else _default_dest(zip_path)
        report = unpack(zip_path, dest)
        if (dest / "project.json").is_file():
            log_to_wiki(dest, f"unpacked transport zip `{zip_path.name}` "
                              f"({report['written']} file(s) written, "
                              f"{report['archived']} archived)")
        if args.delete_zip:
            zip_path.unlink()
            report["zip_deleted"] = True
        reports.append(report)

    if args.as_json:
        print(json.dumps(reports, indent=2))
        return 0
    for r in reports:
        print(f"{Path(r['zip']).name} -> {r['dest']}: {r['written']} written, "
              f"{r['identical_skipped']} identical skipped, "
              f"{r['archived']} archived"
              + (", zip deleted" if r.get("zip_deleted") else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
