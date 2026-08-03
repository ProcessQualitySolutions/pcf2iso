"""Validate PCF structure and geometry before fabrication use.

Checks, per file:
  - header: UNITS-CO-ORDS / UNITS-BORE present
  - every component has the keypoints its type requires
  - elbows/bends have a CENTRE-POINT between their END-POINTs
  - zero-length pipes, missing bores, missing ITEM-CODEs (excluded from MTO)
  - connectivity: how many disconnected islands the model has (a spool
    should usually be one island; more may mean bad coordinates)
  - round-trip: the file re-emits byte-identically through the parser

And, once per workspace the files belong to:
  - no archives (.zip, .7z, .tar.gz, ...) anywhere in the workspace tree
    or the CAD src folder. Zips are transport, never a deliverable, so a
    workspace that contains one has either shipped an archive instead of
    the folder tree or never unpacked a transport zip. This is an ERROR:
    it is the one check here that is about the delivery, not the piping,
    and it is the reason this command is worth running before handing a
    job over. Fix it with unpack_workspace.py (or by deleting the
    archive), never by re-zipping.

Exit code is non-zero when any ERROR-severity issue is found, so the
command doubles as a CI gate.

Examples:
    python validate_pcf.py job/source/
    python validate_pcf.py suspect.pcf --json
    python validate_pcf.py job/source/ --no-workspace-check   # PCFs only
"""

from __future__ import annotations

import argparse
import json

from _common import collect_pcf_files, workspace_guard

from pcf import (  # noqa: E402
    find_project_root,
    parse_document,
    stray_archive_problem,
    write_document,
)
from pcf.geometry import ConnectivityGraph, model_tolerance  # noqa: E402
from pcf.skeys import classify  # noqa: E402


def validate(path) -> list[dict]:
    issues: list[dict] = []

    def issue(severity: str, message: str) -> None:
        issues.append({"file": str(path), "severity": severity, "message": message})

    text = path.read_text(encoding="utf-8", errors="replace")
    doc = parse_document(text, source_path=str(path))

    if write_document(doc) != text:
        issue("WARNING", "file does not round-trip byte-identically (unusual "
                         "formatting); edits via this tool may reformat lines")

    if doc.header_get("UNITS-CO-ORDS") is None:
        issue("ERROR", "missing UNITS-CO-ORDS header")
    if doc.header_get("UNITS-BORE") is None:
        issue("ERROR", "missing UNITS-BORE header")
    if not doc.pipelines:
        issue("ERROR", "no PIPELINE-REFERENCE found")

    comps = doc.real_components()
    if not comps:
        issue("ERROR", "no components found")

    tol = model_tolerance(doc) if comps else 0.0
    for n, comp in enumerate(comps):
        cls = classify(comp.type)
        where = f"{comp.type} #{n} (item {comp.item_code or '?'})"
        eps = comp.end_points
        if cls == "PIPE":
            if len(eps) < 2:
                issue("ERROR", f"{where}: PIPE needs two END-POINTs, has {len(eps)}")
            elif eps[0].distance_to(eps[1]) <= tol:
                issue("WARNING", f"{where}: zero-length pipe")
            if eps and eps[0].bore is None:
                issue("WARNING", f"{where}: END-POINT has no bore")
        elif cls == "ELBOW":
            if len(eps) < 2:
                issue("ERROR", f"{where}: needs two END-POINTs, has {len(eps)}")
            elif comp.centre_points:
                centre = comp.centre_points[0]
                span = eps[0].distance_to(eps[1])
                if (centre.distance_to(eps[0]) > span * 2.5
                        or centre.distance_to(eps[1]) > span * 2.5):
                    issue("WARNING", f"{where}: CENTRE-POINT far from END-POINTs")
        elif cls == "OLET":
            if not comp.centre_points and len(eps) < 2:
                issue("ERROR", f"{where}: needs CENTRE-POINT or two END-POINTs")
        elif cls in ("VALVE", "FLANGE", "REDUCER", "GASKET", "COUPLING"):
            if len(eps) < 2 and not comp.co_ords:
                issue("WARNING", f"{where}: fewer than two END-POINTs")
        if cls in ("PIPE", "VALVE", "FLANGE", "REDUCER", "ELBOW", "TEE") \
                and comp.item_code is None:
            issue("INFO", f"{where}: no ITEM-CODE (excluded from material take-off)")

    if comps:
        graph = ConnectivityGraph(comps, tol)
        islands = graph.connected_sets()
        if len(islands) > 1:
            sizes = sorted((len(group) for group in islands), reverse=True)
            issue("WARNING", f"model is {len(islands)} disconnected islands "
                             f"(component counts: {sizes[:6]})")

    return issues


def validate_workspaces(files) -> list[dict]:
    """Workspace-level checks: one pass per distinct project root."""
    issues: list[dict] = []
    roots: list = []
    for path in files:
        root = find_project_root(path)
        if root is not None and root not in roots:
            roots.append(root)
    for root in roots:
        for stray in workspace_guard(root):
            issues.append({"file": str(root), "severity": "ERROR",
                           "message": stray_archive_problem(stray)})
    return issues


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--json", action="store_true", help="emit JSON to stdout")
    parser.add_argument("--no-workspace-check", action="store_true",
                        help="skip the workspace-level checks (stray "
                             "archives) and lint the PCF files only")
    args = parser.parse_args(argv)

    all_issues: list[dict] = []
    files = collect_pcf_files(args.paths)
    for path in files:
        all_issues.extend(validate(path))
    if not args.no_workspace_check:
        all_issues.extend(validate_workspaces(files))

    if args.json:
        print(json.dumps(all_issues, indent=2))
    else:
        for item in all_issues:
            print(f"{item['severity']:<8} {item['file']}: {item['message']}")
        errors = sum(1 for i in all_issues if i["severity"] == "ERROR")
        warnings = sum(1 for i in all_issues if i["severity"] == "WARNING")
        print(f"\n{len(files)} file(s): {errors} error(s), {warnings} warning(s)")

    return 1 if any(i["severity"] == "ERROR" for i in all_issues) else 0


if __name__ == "__main__":
    raise SystemExit(main())
