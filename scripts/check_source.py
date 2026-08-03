"""Audit the project's source/ snapshot against the CAD-managed src folder.

PCF exports usually live in a structured CAD/Autodesk resource folder that
this tooling must never modify. The project workspace therefore keeps its
own snapshot: every original PCF is copied unaltered into <project>/source/
and all work happens on those copies. This script is the revision audit --
it diffs the src folder against the snapshot (file list plus byte-for-byte
content of each matching file) and reports:

    new        in the src folder, not yet snapshotted
    changed    content differs (the CAD side re-exported it)
    missing    snapshotted, but gone from the src folder
    unchanged  identical

The compare is deterministic and fast: sizes first, full bytes only when
sizes match. Split sheets (<stem>_SHT_N.pcf) are DERIVED files and are
always excluded from the audit on both sides; finding one in source/ or the
src folder is reported as a problem.

The audit also sweeps both trees for archives (.zip, .7z, .tar.gz, ...).
Zips are transport, never a deliverable, so one found in the workspace or
the CAD folder is a problem too: unpack it with unpack_workspace.py and
delete it. Running this at the start of every session is what makes that
check routine.

--pull copies new and changed files into source/ (archiving what they
replace -- nothing is ever deleted) and logs the wiki. After a pull,
re-render the affected drawings and reconcile welds (reconcile_welds.py).

The src folder resolves from --src, else project.json's "src_dir".
--save-src persists --src to project.json so future runs need no flag.

Examples:
    python check_source.py                          # audit, from inside the project
    python check_source.py --json
    python check_source.py --src "C:/jobs/4711/Plant3D/Isometrics" --save-src
    python check_source.py --pull
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from _common import print_workspace_guard, workspace_guard  # bootstraps src/

from pcf import (  # noqa: E402
    SOURCE_DIR,
    archive_file,
    find_project_root,
    is_sheet_pcf,
    load_config,
    log_to_wiki,
    resolve_src_dir,
    save_config,
    stray_archive_problem,
)


def _files_identical(a: Path, b: Path) -> bool:
    if a.stat().st_size != b.stat().st_size:
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            block_a = fa.read(1 << 16)
            block_b = fb.read(1 << 16)
            if block_a != block_b:
                return False
            if not block_a:
                return True


def _scan_src(src: Path, project_root: Path) -> tuple[dict[str, Path], list[str]]:
    """Map filename -> path for every master PCF under src (recursive),
    skipping anything inside the project workspace itself."""
    problems: list[str] = []
    found: dict[str, Path] = {}
    root_resolved = project_root.resolve()
    for path in sorted(src.rglob("*.pcf")):
        try:
            path.resolve().relative_to(root_resolved)
            continue  # inside the workspace (e.g. src/pcf2isometric/source)
        except ValueError:
            pass
        if is_sheet_pcf(path):
            problems.append(f"split sheet in the src folder (derived file, "
                            f"should not live there): {path}")
            continue
        if path.name in found:
            problems.append(f"duplicate filename in src folder, keeping "
                            f"{found[path.name]}, ignoring {path}")
            continue
        found[path.name] = path
    return found, problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--project", metavar="DIR",
                        help="project root (default: walk up from the current dir)")
    parser.add_argument("--src", metavar="DIR",
                        help="the CAD-managed PCF folder (default: project.json src_dir)")
    parser.add_argument("--save-src", action="store_true",
                        help="persist --src to project.json")
    parser.add_argument("--pull", action="store_true",
                        help="copy new/changed files into source/ (archive replaced)")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="machine-readable output")
    args = parser.parse_args(argv)

    root = Path(args.project) if args.project else find_project_root(Path.cwd())
    if root is None or not (Path(root) / "project.json").is_file():
        raise SystemExit("no project found -- run init_project.py first or pass --project")
    root = Path(root)
    config = load_config(root)

    if args.save_src and not args.src:
        raise SystemExit("--save-src needs --src")
    if args.src:
        src = Path(args.src)
        if args.save_src:
            config.src_dir = str(src)
            save_config(root, config)
            log_to_wiki(root, f"src folder set to `{src}`")
            print(f"saved src_dir to project.json: {src}")
    else:
        src = resolve_src_dir(root, config)
    if src is None:
        raise SystemExit("no src folder configured -- pass --src (add --save-src "
                         "to remember it in project.json)")
    if not src.is_dir():
        raise SystemExit(f"src folder not found: {src}")

    source_dir = root / SOURCE_DIR
    source_dir.mkdir(exist_ok=True)

    src_files, problems = _scan_src(src, root)
    snapshot: dict[str, Path] = {}
    for path in sorted(source_dir.glob("*.pcf")):
        if is_sheet_pcf(path):
            problems.append(f"split sheet in source/ (derived file, belongs in "
                            f"working/): {path}")
            continue
        snapshot[path.name] = path

    # Zips are transport, never a deliverable: an archive in either tree is
    # as much a defect as a derived sheet in source/, and it belongs in the
    # same problems list so --json's in_sync goes false.
    strays = workspace_guard(root, src)
    problems.extend(stray_archive_problem(path) for path in strays)

    new = sorted(set(src_files) - set(snapshot))
    missing = sorted(set(snapshot) - set(src_files))
    changed: list[str] = []
    unchanged: list[str] = []
    for name in sorted(set(src_files) & set(snapshot)):
        if _files_identical(src_files[name], snapshot[name]):
            unchanged.append(name)
        else:
            changed.append(name)

    pulled: list[str] = []
    if args.pull:
        for name in new + changed:
            target = source_dir / name
            if target.exists():
                archived = archive_file(target)
                if not args.as_json:
                    print(f"archived previous {name} -> {archived}")
            shutil.copy2(src_files[name], target)
            pulled.append(name)
        if pulled:
            log_to_wiki(root, f"pulled {len(pulled)} file(s) from `{src}` into "
                              "source/: " + ", ".join(f"`{n}`" for n in pulled)
                              + " -- re-render affected drawings and reconcile welds")

    if args.as_json:
        print(json.dumps({
            "project": str(root),
            "src": str(src),
            "new": new,
            "changed": changed,
            "missing": missing,
            "unchanged_count": len(unchanged),
            "pulled": pulled,
            "problems": problems,
            "stray_archives": [str(p) for p in strays],
            "deliverable": str(root),
            "in_sync": not (new or changed or missing or problems),
        }, indent=2))
    else:
        print(f"src: {src}")
        print(f"snapshot: {source_dir}")
        for name in new:
            print(f"  NEW      {name}")
        for name in changed:
            print(f"  CHANGED  {name}")
        for name in missing:
            print(f"  MISSING  {name} (in source/, gone from src folder)")
        print(f"  unchanged: {len(unchanged)}")
        for problem in problems:
            print(f"  PROBLEM: {problem}")
        if pulled:
            print(f"pulled {len(pulled)} file(s) into source/ -- re-render "
                  "affected drawings and reconcile welds")
        elif new or changed:
            print("run with --pull to copy new/changed files into source/")
        elif not missing and not problems:
            print("source/ is in sync with the src folder")
        # Already scanned above; re-printing the banner here is what makes
        # a stray archive impossible to miss in the session-start audit.
        print_workspace_guard(root, src, deliverable=False, strays=strays)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
