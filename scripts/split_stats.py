"""Read-only split statistics: the four-option table for any set of PCFs.

Step 1 of the three-step workflow:

  1. split_stats.py <files/dirs>   -- generate the stats (this script:
     writes nothing, renders nothing, never touches project.json)
  2. decide -- show the user the table, pick an option (or let the
     recommendation stand)
  3. process_pcf.py <files> --split <choice> --apply -- split + render +
     export every CSV in one process

One invocation covers a whole collection: pass files or directories and
the report has one section per file plus the job-level aggregate --
NEVER loop this script over files one at a time. Per-file sections
matter when a batch is mixed (one file wants hybrid, another needs no
split): each file can then get its own process_pcf.py run, while a
uniform batch gets one run for everything.

The four options, per file and aggregated:

  1. none      no split -- one drawing per master file
  2. key       one sheet per value of the best grouping attribute
  3. distance  geometric sheets at the separation distance
  4. hybrid    distance sheets + spool labels + field welds declared
               between spools

Each shows predicted drawings and average components per drawing; the
recommendation targets 10-20 components per drawing (soft -- override
with --target MIN-MAX or project.json target_min/max_components).

Step 1 is skippable. A user who already knows the split they want can say
so and go straight to `process_pcf.py --express --split <mode>`, which
never runs these stats -- the fastest path from PCF to drawings. That is
a choice for the user to make explicitly, not one to infer from the fact
that they mentioned a preference: skipping means nobody sees the table
above before the sheets are cut.

Examples:
    python split_stats.py source/                 # whole job, table + rec
    python split_stats.py source/ --json          # machine-readable
    python split_stats.py big.pcf --distance 50 --target 5-30
"""

from __future__ import annotations

import argparse
import json

from _common import collect_pcf_files, load_or_exit

from pcf import (  # noqa: E402
    build_split_options,
    combine_file_options,
    find_project_root,
    is_sheet_pcf,
    load_config,
    options_are_trivial,
    recommend_option,
    survey_report,
)


def _parse_target(spec: str | None, config) -> tuple[int, int]:
    if spec:
        lo, sep, hi = spec.partition("-")
        try:
            if not sep:
                raise ValueError
            tmin, tmax = int(lo), int(hi)
        except ValueError:
            raise SystemExit(f"--target expects MIN-MAX (e.g. 10-20), got {spec!r}")
        if tmin <= 0 or tmax < tmin:
            raise SystemExit(f"--target range is invalid: {spec!r}")
        return tmin, tmax
    if config is not None:
        return config.target_min_components, config.target_max_components
    return 10, 20


def _option_cell(o: dict) -> str:
    cell = f"{o['id']} {o['drawings']}@{o['avg_components']:g}"
    if o["id"] == "key":
        cell += f" ({o['key']})"
    if o["id"] == "hybrid" and o.get("field_welds"):
        cell += f" +{o['field_welds']}FW"
    return cell


def _print_table(options: list[dict], rec: dict, indent: str = "  ") -> None:
    for o in options:
        details = {
            "none": "full-file render",
            "key": f"one sheet per {o.get('key')}",
            "distance": (f"split at separation distance {o['distance']:g}"
                         if o.get("distance")
                         else "split at the default separation distance"),
            "hybrid": ("distance sheets + spool labels + "
                       f"{o.get('field_welds', 0)} field weld(s) declared "
                       "between spools"),
        }[o["id"]]
        print(f"{indent}{o['option']}. {o['id']:<9} {o['drawings']:>5} "
              f"drawing(s)  avg {o['avg_components']:g} comps/drawing  {details}")
    print(f"{indent}recommended: option {rec['option']} ({rec['id']}) -- "
          f"{rec['reason']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--distance", type=float, metavar="D",
                        help="separation distance for the distance/hybrid "
                             "options (default: project split_distance, else "
                             "1 inch / 25 mm)")
    parser.add_argument("--target", metavar="MIN-MAX",
                        help="soft components-per-drawing target used to rank "
                             "the options (default 10-20, or project.json "
                             "target_min/max_components)")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="machine-readable output")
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
    tmin, tmax = _parse_target(args.target, config)
    distance = args.distance if args.distance is not None else (
        config.split_distance if config else None)

    docs = [(source, load_or_exit(source)) for source in sources]
    reports = [survey_report(doc, source) for source, doc in docs]

    per_file = []
    for (source, doc), report in zip(docs, reports):
        options = build_split_options([(source, doc)], distance,
                                      reports=[report])
        per_file.append({
            "file": str(source),
            "components": report["component_count"],
            "options": options,
            "recommendation": recommend_option(options, tmin, tmax),
            "trivial": options_are_trivial(options, 1),
        })

    if len(docs) > 1:
        # Derived from the per-file tables -- no geometry pass runs twice.
        agg_options = combine_file_options(
            docs, reports, [e["options"] for e in per_file], distance)
    else:
        agg_options = per_file[0]["options"]
    aggregate = {
        "files": len(docs),
        "components": sum(r["component_count"] for r in reports),
        "options": agg_options,
        "recommendation": recommend_option(agg_options, tmin, tmax),
        "trivial": options_are_trivial(agg_options, len(docs)),
    }

    if args.as_json:
        print(json.dumps({
            "target_components_per_drawing": [tmin, tmax],
            "aggregate": aggregate,
            "files": per_file,
        }, indent=2))
        return 0

    if len(per_file) > 1:
        print("per file (drawings@avg-comps):")
        for entry in per_file:
            name = entry["file"].rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
            cells = " | ".join(_option_cell(o) for o in entry["options"])
            print(f"  {name} ({entry['components']} comps): {cells} "
                  f"-> {entry['recommendation']['id']}")
        print()
    print(f"=== job aggregate: {aggregate['files']} file(s), "
          f"{aggregate['components']} components (soft target {tmin}-{tmax} "
          "components/drawing, user can override)")
    _print_table(aggregate["options"], aggregate["recommendation"])
    if aggregate["trivial"]:
        print("nothing to decide -- no grouping key and every file is one "
              "connected group; process_pcf.py will render directly")
    else:
        print("next: ask the user, then process_pcf.py <files> "
              "--split <none|key|distance|hybrid> [--key K] [--distance D] "
              "--apply")
        print("also tell the user: when they already know the split they "
              "want, saying so up front skips this stats pass entirely "
              "(process_pcf.py --express) -- faster, at the cost of nobody "
              "seeing these numbers first")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
