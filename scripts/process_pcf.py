"""One-command pipeline: decide the split, split, render, export CSVs.

The context-safe way from CAD export to finished drawings. One process does
everything a job needs: it picks the split scheme, cuts the sheets, renders
every drawing, and writes the welds/BOM/cuts CSVs -- the agent never opens
a PCF, it reads this script's summary instead.

Decision ladder for the split scheme (first match wins):

  1. --key K or --distance D on the command line
  2. project.json split_key (the persisted job scheme)
  3. survey all files: full-coverage keys whose value-groups are connected
     islands of piping (cohesion >= 50%) with meaningful sheets (>= 3
     components on average) are plausible schemes. One plausible key --
     or several that propose the SAME sheet count (the same partition
     under different names, e.g. SPOOL-IDENTIFIER vs PIPELINE-REFERENCE)
     -- is used automatically, best-ranked first.
  4. plausible keys that disagree on sheet count (spool-level vs
     line-level granularity) -> STOP with status needs_decision and the
     ranked list; ask the user, re-run with --key
  5. no plausible key -> distance grouping (geometric fallback);
     low-cohesion repeats (ITEM-CODE, WEIGHT...) never trigger a question

Files that come out as ONE sheet render immediately, always. Files that
need splitting are only written when --apply is given or project auto_split
is on; otherwise the run reports the plan with status needs_confirmation --
ask the user "Would you like me to split this into N drawings?" and re-run
with --apply. So a job is at most two invocations: one to look, one to
pull the trigger (or exactly one, once auto_split/split_key are persisted).

A survey-decided key that gets applied is persisted to project.json as the
job's split_key, so the next run skips the survey.

Examples:
    python process_pcf.py source/                 # decide + plan (or render)
    python process_pcf.py source/ --apply         # pull the trigger
    python process_pcf.py source/ --key SPOOL-IDENTIFIER --apply
    python process_pcf.py big.pcf --distance 50 --apply --json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from _common import collect_pcf_files, load_or_exit, render_artifacts

import split_by_key as sbk

from pcf import (  # noqa: E402
    archive_file,
    default_split_distance,
    derive_welds,
    find_project_root,
    is_sheet_pcf,
    load_config,
    log_to_wiki,
    save,
    save_config,
    split_by_distance,
    split_by_key,
    survey_split_keys,
    working_dir_for,
)


def _survey_report(doc, source: Path) -> dict:
    """split_by_key-shaped survey report from an already-loaded document."""
    comps = doc.real_components()
    surveys = survey_split_keys(doc, with_cohesion=True)
    return {
        "file": str(source),
        "component_count": len(comps),
        "pipeline_count": len(doc.pipelines),
        "keys": [
            {
                "key": s.key,
                "present": s.present,
                "coverage": round(s.coverage, 4),
                "distinct": s.distinct,
                "candidate": s.is_candidate,
                "cohesion": None if s.cohesion is None else round(s.cohesion, 4),
                "avg_group_size": round(s.present / s.distinct, 2) if s.distinct else 0,
            }
            for s in surveys
        ],
    }


def _decide_scheme(args, config, docs) -> dict:
    """Walk the decision ladder. Returns a scheme dict; type 'undecided'
    means the survey was ambiguous and the user must pick."""
    if args.key:
        return {"type": "key", "key": args.key.strip().upper(),
                "decided_by": "cli"}
    if args.distance is not None:
        return {"type": "distance", "distance": args.distance,
                "decided_by": "cli"}
    if config is not None and config.split_key:
        return {"type": "key", "key": config.split_key, "decided_by": "project"}

    reports = [_survey_report(doc, source) for source, doc in docs]
    candidates = sbk._aggregate(reports)
    # Plausible schemes need BOTH marks. Cohesion: real spool/line keys
    # survey at 75-100% on production exports (some spools legitimately
    # model as disjoint islands), repeats like ITEM-DESCRIPTION at 8-20%
    # -- 50% splits those cleanly. Group size: on small files a repeat
    # (WEIGHT, ITEM-CODE) can look coherent, but its tell is near-
    # singleton sheets; a real spool averages several components.
    plausible = [
        c for c in candidates
        if c["min_cohesion"] is not None and c["min_cohesion"] >= 0.5
        and c["avg_group_size"] >= 3
    ]
    if plausible:
        if len({c["total_sheets"] for c in plausible}) == 1:
            # Same partition under different names: take the best-ranked
            # (a real attribute outranks the PIPELINE-REFERENCE pseudo-key).
            return {"type": "key", "key": plausible[0]["key"],
                    "decided_by": "survey", "candidates": candidates}
        return {"type": "undecided", "decided_by": "survey",
                "candidates": plausible}
    if config is not None and config.split_distance:
        return {"type": "distance", "distance": config.split_distance,
                "decided_by": "project"}
    return {"type": "distance", "distance": None, "decided_by": "fallback"}


def _split(doc, scheme):
    if scheme["type"] == "key":
        return split_by_key(doc, scheme["key"])
    distance = scheme["distance"]
    if distance is None:
        distance = default_split_distance(doc.units_coords)
    return split_by_distance(doc, distance)


def _sheet_targets(source: Path, result, out_dir: Path) -> list[tuple[Path, str | None]]:
    """(target path, grouping value) per part, matching the split scripts'
    naming exactly: _SPL_<value> for key splits, _SHT_<n> for distance."""
    if result.labels is not None:
        names = sbk._sheet_names(source.stem, result.labels)
        return [(out_dir / name, label)
                for name, label in zip(names, result.labels)]
    return [(out_dir / f"{source.stem}_SHT_{n}.pcf", None)
            for n in range(1, len(result.parts) + 1)]


def _artifact_names(paths) -> list[str]:
    return [p.name for p in paths]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--key", metavar="KEY",
                        help="split by this grouping attribute (skips the survey)")
    parser.add_argument("--distance", type=float, metavar="D",
                        help="split by separation distance in native units")
    parser.add_argument("--apply", action="store_true",
                        help="write sheets that need splitting (files that "
                             "need no split always render)")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="machine-readable output")
    parser.add_argument("--out-dir", metavar="DIR",
                        help="sheet folder (default: project working/)")
    args = parser.parse_args(argv)
    if args.key and args.distance is not None:
        raise SystemExit("--key and --distance are mutually exclusive")

    sources = []
    for source in collect_pcf_files(args.paths):
        if is_sheet_pcf(source):
            print(f"skipping {source.name}: already a derived sheet")
            continue
        sources.append(source)
    if not sources:
        raise SystemExit("no master .pcf files to work on")

    root = find_project_root(sources[0])
    config = load_config(root) if root else None
    apply = args.apply or bool(config.auto_split if config else False)

    docs = [(source, load_or_exit(source)) for source in sources]
    scheme = _decide_scheme(args, config, docs)

    if scheme["type"] == "undecided":
        out = {"status": "needs_decision", "scheme": None,
               "candidates": scheme["candidates"], "files": []}
        if args.as_json:
            print(json.dumps(out, indent=2))
        else:
            print("no fully coherent grouping key -- ask the user which "
                  "split to use, then re-run with --key (or --distance):")
            for e in scheme["candidates"]:
                cohesion = ("cohesion n/a" if e["min_cohesion"] is None
                            else f"min cohesion {e['min_cohesion']:.0%}")
                print(f"  {e['key']:<28} {e['total_sheets']:>5} sheets total  "
                      f"{cohesion}  avg {e['avg_group_size']:g} comps/sheet")
        return 0

    if not args.as_json:
        bits = (f"key {scheme['key']}" if scheme["type"] == "key"
                else f"distance {scheme['distance'] or 'default'}")
        print(f"split scheme: {bits} (decided by {scheme['decided_by']})")

    status = "ok"
    file_reports = []
    persisted_key = False
    for source, doc in docs:
        result = _split(doc, scheme)
        report = {"file": str(source), "sheet_count": len(result.parts)}
        file_reports.append(report)

        if len(result.parts) == 1:
            render_result, paths = render_artifacts(doc, source, {})
            report["action"] = "rendered"
            report["artifacts"] = _artifact_names(paths)
            if not args.as_json:
                print(f"{source.name}: one sheet -- rendered {paths[0].name} "
                      f"({len(render_result.welds)} welds)")
            continue

        out_dir = Path(args.out_dir) if args.out_dir else working_dir_for(source)
        targets = _sheet_targets(source, result, out_dir)
        report["sheets"] = [
            {"sheet": target.name, "value": value,
             "components": len(part.real_components()),
             "welds": len(derive_welds(part))}
            for (target, value), part in zip(targets, result.parts)
        ]

        if not apply:
            status = "needs_confirmation"
            report["action"] = "awaiting_confirmation"
            if not args.as_json:
                print(f"{source.name}: {len(targets)} sheets proposed -- ask "
                      "the user, then re-run with --apply")
                for entry in report["sheets"]:
                    value = f" (value {entry['value']})" if entry["value"] else ""
                    print(f"  {entry['sheet']}: {entry['components']} "
                          f"components, {entry['welds']} welds{value}")
            continue

        out_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for (target, _value), part in zip(targets, result.parts):
            if target.exists():
                archived = archive_file(target)
                print(f"archived previous {target.name} -> {archived}")
            save(part, target)
            written.append(target)

        file_root = find_project_root(source)
        if file_root is not None:
            how = (f"by {scheme['key']}" if scheme["type"] == "key"
                   else "by distance")
            log_to_wiki(file_root, f"split `{source.name}` {how} into "
                        f"{len(written)} sheets ("
                        + ", ".join(f"`{w.name}`" for w in written[:12])
                        + (", ..." if len(written) > 12 else "")
                        + ") -- derived files; CSV exports come from the sheets")

        report["action"] = "split_and_rendered"
        for entry, target in zip(report["sheets"], written):
            part_doc = load_or_exit(target)
            render_result, paths = render_artifacts(part_doc, target, {})
            entry["artifacts"] = _artifact_names(paths)
            if not args.as_json:
                print(f"  rendered {paths[0].name} "
                      f"({len(render_result.welds)} welds)")

        # A survey-decided key that got applied becomes the job scheme.
        if (scheme["decided_by"] == "survey" and scheme["type"] == "key"
                and root is not None and config is not None
                and config.split_key != scheme["key"] and not persisted_key):
            config.split_key = scheme["key"]
            save_config(root, config)
            log_to_wiki(root, f"split policy: split_key={scheme['key']} "
                        "(decided by survey, persisted by process_pcf)")
            persisted_key = True
            if not args.as_json:
                print(f"saved split_key={scheme['key']} to project.json")

    if args.as_json:
        print(json.dumps({
            "status": status,
            "scheme": {k: v for k, v in scheme.items() if k != "candidates"},
            "files": file_reports,
        }, indent=2))
    elif status == "needs_confirmation":
        print("nothing was written -- confirm with the user, then re-run "
              "with --apply (or persist auto_split on)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
