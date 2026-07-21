"""Survey grouping parameters and split PCFs by one of them -- the spool path.

Distance splitting groups by geometry; many exports carry a better,
authoritative grouping right in the file (SPOOL-IDENTIFIER, a line-number
field, AREA...). This tool turns that into a fast two-command workflow over
any number of files in a single process -- never open a PCF by hand to hunt
for a split scheme.

Three modes:

  survey (default, no --key)
      Census every scalar attribute across all given files (a text pass --
      milliseconds per file) and rank split candidates: keys present on
      EVERY component with more than one value, scored by spatial cohesion.
      Cohesion 1.00 means each value is one connected island of piping --
      the signature of a true spool/line grouping; low cohesion means the
      key merely repeats (ITEM-CODE, PIPING-SPEC). Present the top
      candidates to the user and let them pick.

  check (--key K)
      Propose the sheets, one per distinct value, named
      <stem>_SPL_<value>.pcf, with component/weld counts. Writes nothing.
      Also the mandatory pre-render check when project.json has split_key.

  apply (--key K --apply)
      Write the sheets to the project working/ folder (or --out-dir),
      archive anything replaced, and render every sheet. Sheets are DERIVED
      files: excluded from the source audit; every CSV export/upload comes
      from the sheets, never the master.

The pseudo-key PIPELINE-REFERENCE is always available: it groups by the
owning pipeline block. Components missing the key (bare welds, gap
couplings) inherit the value of their nearest connected neighbour.

Persisting policy (saved to project.json):
    --set-key               store --key as the job's split_key
    --auto-split on|off     let the agent split without asking first

Examples:
    python split_by_key.py source/                        # survey the job
    python split_by_key.py big.pcf --key SPOOL-IDENTIFIER
    python split_by_key.py source/ --key SPOOL-IDENTIFIER --apply --set-key
    python split_by_key.py source/ --apply --no-render    # bulk stage, render later
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from _common import collect_pcf_files, load_or_exit, render_artifacts

from pcf import (  # noqa: E402
    archive_file,
    derive_welds,
    find_project_root,
    is_sheet_pcf,
    load_config,
    log_to_wiki,
    sanitize_sheet_value,
    save,
    save_config,
    split_by_key,
    survey_split_keys,
    working_dir_for,
)

# Survey text output caps (full detail is always in --json).
_TOP_CANDIDATES = 6
_TOP_OTHERS = 8


def _survey_file(source: Path, with_cohesion: bool) -> dict:
    doc = load_or_exit(source)
    comps = doc.real_components()
    surveys = survey_split_keys(doc, with_cohesion=with_cohesion)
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


def _aggregate(reports: list[dict]) -> list[dict]:
    """Keys that are split candidates in EVERY surveyed file, ranked."""
    per_key: dict[str, list[dict]] = {}
    for report in reports:
        for entry in report["keys"]:
            per_key.setdefault(entry["key"], []).append(entry)
    out = []
    for key, entries in per_key.items():
        if len(entries) < len(reports):
            continue
        if not all(e["candidate"] for e in entries):
            continue
        cohesions = [e["cohesion"] for e in entries if e["cohesion"] is not None]
        out.append({
            "key": key,
            "files": len(entries),
            "total_sheets": sum(e["distinct"] for e in entries),
            "min_cohesion": min(cohesions) if cohesions else None,
            "avg_group_size": round(
                sum(e["present"] for e in entries)
                / sum(e["distinct"] for e in entries), 2),
        })
    out.sort(key=lambda e: (
        -(e["min_cohesion"] if e["min_cohesion"] is not None else -1.0),
        e["total_sheets"], e["key"] == "PIPELINE-REFERENCE", e["key"],
    ))
    return out


def _print_survey(reports: list[dict], aggregate: list[dict]) -> None:
    for report in reports:
        print(f"\n=== {report['file']}  ({report['component_count']} components, "
              f"{report['pipeline_count']} pipelines)")
        candidates = [e for e in report["keys"] if e["candidate"]]
        others = [e for e in report["keys"] if not e["candidate"]]
        if candidates:
            print("  split candidates (full coverage, grouping values):")
            for e in candidates[:_TOP_CANDIDATES]:
                cohesion = ("cohesion n/a" if e["cohesion"] is None
                            else f"cohesion {e['cohesion']:.0%}")
                print(f"    {e['key']:<28} {e['distinct']:>5} sheets  "
                      f"{cohesion}  avg {e['avg_group_size']:g} comps/sheet")
        else:
            print("  no full-coverage grouping key -- use split_by_distance.py")
        if others:
            bits = ", ".join(
                f"{e['key']} ({e['coverage']:.0%} cov, {e['distinct']} values)"
                for e in others[:_TOP_OTHERS])
            print(f"  other keys: {bits}")
    if len(reports) > 1:
        print("\n=== across all files")
        if aggregate:
            print("  keys usable on every file:")
            for e in aggregate:
                cohesion = ("cohesion n/a" if e["min_cohesion"] is None
                            else f"min cohesion {e['min_cohesion']:.0%}")
                print(f"    {e['key']:<28} {e['total_sheets']:>5} sheets total  "
                      f"{cohesion}  avg {e['avg_group_size']:g} comps/sheet")
        else:
            print("  no key is a split candidate in every file")


def _sheet_names(stem: str, labels: list[str]) -> list[str]:
    """Deterministic _SPL_ sheet names, de-duplicated after sanitizing."""
    used: set[str] = set()
    names = []
    for label in labels:
        safe = sanitize_sheet_value(label)
        candidate = safe
        n = 2
        while candidate.lower() in used:
            candidate = f"{safe}-{n}"
            n += 1
        used.add(candidate.lower())
        names.append(f"{stem}_SPL_{candidate}.pcf")
    return names


def _sheet_plan(source: Path, result) -> list[dict]:
    names = _sheet_names(source.stem, result.labels or [])
    plan = []
    for name, label, part in zip(names, result.labels or [], result.parts):
        plan.append({
            "sheet": name,
            "value": label,
            "components": len(part.real_components()),
            "welds": len(derive_welds(part)),
            "pipelines": [p.reference for p in part.pipelines],
        })
    return plan


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--key", metavar="KEY",
                        help="grouping attribute (e.g. SPOOL-IDENTIFIER, or the "
                             "pseudo-key PIPELINE-REFERENCE); default: project "
                             "split_key, else survey mode")
    parser.add_argument("--survey", action="store_true",
                        help="force survey mode even when a key is configured")
    parser.add_argument("--no-cohesion", action="store_true",
                        help="survey without the geometry cohesion score "
                             "(fastest possible pass over huge jobs)")
    parser.add_argument("--apply", action="store_true",
                        help="write and render the sheets (default: check only)")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="machine-readable output")
    parser.add_argument("--out-dir", metavar="DIR",
                        help="sheet folder for --apply (default: project working/)")
    parser.add_argument("--no-render", action="store_true",
                        help="with --apply: write sheets without rendering "
                             "(bulk staging only -- render before presenting)")
    parser.add_argument("--set-key", action="store_true",
                        help="save --key to project.json as the job's split_key")
    parser.add_argument("--auto-split", choices=["on", "off"],
                        help="save auto_split to project.json (on = the agent "
                             "splits without asking)")
    args = parser.parse_args(argv)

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

    # Persist policy changes first so a bare policy call needs no split.
    if args.set_key and not args.key:
        raise SystemExit("--set-key needs --key")
    if root is not None and config is not None:
        changed = []
        if args.set_key:
            config.split_key = args.key.strip().upper()
            changed.append(f"split_key={config.split_key}")
        if args.auto_split:
            config.auto_split = args.auto_split == "on"
            changed.append(f"auto_split={config.auto_split}")
        if changed:
            save_config(root, config)
            log_to_wiki(root, "split policy: " + ", ".join(changed))
            print(f"saved to project.json: {', '.join(changed)}")
    elif args.set_key or args.auto_split:
        print("note: no project.json found -- policy flags not persisted")

    key = args.key
    if key is None and config is not None and config.split_key:
        key = config.split_key
    if key is not None:
        key = key.strip().upper()

    # ---- survey mode -----------------------------------------------------
    if args.survey or key is None:
        reports = [_survey_file(s, not args.no_cohesion) for s in sources]
        aggregate = _aggregate(reports)
        if args.as_json:
            print(json.dumps({
                "files": reports,
                "candidates_all_files": aggregate,
            }, indent=2))
        else:
            _print_survey(reports, aggregate)
            if aggregate:
                best = aggregate[0]["key"]
                print(f"\nnext: split_by_key.py <files> --key {best} "
                      "(add --apply to write, --set-key to persist)")
        return 0

    if args.apply and len(sources) > 1 and not args.no_render:
        print(f"splitting and rendering {len(sources)} master files -- "
              "use --no-render to bulk stage first if this is slow")

    # ---- check / apply ---------------------------------------------------
    auto_split = bool(config.auto_split) if config else False
    all_reports = []
    for source in sources:
        doc = load_or_exit(source)
        result = split_by_key(doc, key)
        plan = _sheet_plan(source, result)
        all_reports.append({
            "file": str(source),
            "key": key,
            "sheet_count": len(plan),
            "split_needed": len(plan) > 1,
            "auto_split": auto_split,
            "sheets": plan,
        })

        if not args.apply:
            if not args.as_json:
                print(f"{source.name}: {len(plan)} sheet(s) by {key} "
                      f"(auto_split {'on' if auto_split else 'off'})")
                for entry in plan:
                    print(f"  {entry['sheet']}: value {entry['value']}, "
                          f"{entry['components']} components, "
                          f"{entry['welds']} welds")
                if len(plan) == 1:
                    print("  no split needed")
            continue

        if len(plan) == 1:
            print(f"{source.name}: one {key} value -- nothing to split")
            continue

        out_dir = Path(args.out_dir) if args.out_dir else working_dir_for(source)
        out_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for entry, part in zip(plan, result.parts):
            target = out_dir / entry["sheet"]
            if target.exists():
                archived = archive_file(target)
                print(f"archived previous {target.name} -> {archived}")
            save(part, target)
            written.append(target)
            print(f"wrote {target} ({entry['components']} components, "
                  f"value {entry['value']})")

        file_root = find_project_root(source)
        if file_root is not None:
            log_to_wiki(file_root, f"split `{source.name}` by {key} into "
                        f"{len(written)} sheets ("
                        + ", ".join(f"`{w.name}`" for w in written[:12])
                        + (", ..." if len(written) > 12 else "")
                        + ") -- sheets are derived files, excluded from the "
                          "source audit; CSV exports come from the sheets")

        if not args.no_render:
            for target in written:
                part_doc = load_or_exit(target)
                render_result, paths = render_artifacts(part_doc, target, {})
                print(f"rendered {paths[0].name} "
                      f"({len(render_result.welds)} welds)")

    if args.as_json:
        print(json.dumps(all_reports if len(all_reports) > 1 else all_reports[0],
                         indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
