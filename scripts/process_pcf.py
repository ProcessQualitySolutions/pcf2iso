"""One-command pipeline: offer the split options, split, render, export CSVs.

The context-safe way from CAD export to finished drawings. One process does
everything a job needs: it sizes up every split option, cuts the sheets,
renders every drawing, and writes the welds/BOM/cuts CSVs -- the agent never
opens a PCF, it reads this script's summary instead.

Splitting by a spool key and splitting by distance are not rivals -- they
are different granularities, and the right one depends on how many
components land on each drawing (soft target: 10-20, tunable via --target
or project.json target_min/max_components). So the first run presents FOUR
options, each with its predicted drawing count and average components per
drawing:

  1. none      no split -- render each master file as one drawing
               (the common PCF use pattern)
  2. key       one sheet per value of a grouping attribute
               (SPOOL-IDENTIFIER, line number...)
  3. distance  geometric sheets: groups further apart than the split
               distance become separate drawings
  4. hybrid    distance sheets, PLUS spool labels drawn on each sheet and
               every weld joining two spools declared a FIELD WELD ("F.W."
               on the sheet face, label FW and "Field Weld" in the welds
               CSV notes column) -- big readable drawings that keep spool
               traceability

The stats behind the menu are also available standalone (read-only, no
writes, no renders) from split_stats.py -- use that when the user wants
per-file breakdowns or when stats and rendering happen in separate steps.

Rendering happens in one pass at the end, after every sheet of every file
has been cut. That is not just tidiness: a continuation callout has to name
the *next drawing*, which no single sheet knows, so the whole set is
resolved together (see pcf/continuations.py) and each sheet is drawn with
its own continuations already worked out.

Decision ladder (first match wins):

  1. --split MODE (with --key / --distance as parameters) on the command
     line; bare --key implies --split key, bare --distance implies
     --split distance
  2. project.json split_mode (the persisted job policy; a legacy split_key
     alone implies "key")
  3. otherwise: the four-option menu above -> STOP with status
     needs_decision; show the user the table and the recommendation, ask
     which they want, re-run with --split <choice> --apply. With project
     auto_split true the recommended option is applied automatically.
     (When no grouping key exists and every file is one connected group,
     there is nothing to decide -- files just render.)

Express mode (--express) is rung 1 with the analysis pass explicitly
disowned: it says "the user already told me the answer, do not size up
the options". It requires a mode on the command line (--split, or a bare
--key/--distance that implies one), implies --apply, and records itself
as decided_by "express" in the JSON, the printed summary, and wiki.md, so
the record shows the choice was the user's instruction rather than this
script's recommendation. Use it ONLY on explicit instruction to skip the
analysis -- the mere presence of a preference is not the same thing, and
without the stats nobody has seen the drawing counts the other three
options would have produced.

Files that come out as ONE sheet render immediately, always. Files that
need splitting are only written when --apply is given or project auto_split
is on; otherwise the run reports the plan with status needs_confirmation --
ask the user "Would you like me to split this into N drawings?" and re-run
with --apply. So a job is at most two invocations: one to look, one to
pull the trigger (or exactly one, once split_mode/auto_split are persisted).

An applied choice (CLI or auto-recommended) is persisted to project.json as
the job's split_mode, so the next run skips the menu.

Examples:
    python process_pcf.py source/                 # options menu (or render)
    python process_pcf.py source/ --split key --key SPOOL-IDENTIFIER --apply
    python process_pcf.py source/ --split hybrid --apply
    python process_pcf.py source/ --split none --apply
    python process_pcf.py big.pcf --distance 50 --apply --json
    # user said "skip the analysis, split hybrid on SPOOL-IDENTIFIER":
    python process_pcf.py source/ --express --split hybrid --key SPOOL-IDENTIFIER
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from _common import (
    add_render_style_flags,
    render_style_overrides,
    collect_pcf_files,
    load_or_exit,
    print_workspace_guard,
    render_artifacts,
    resolve_render_options,
    workspace_guard,
)

import split_by_key as sbk

from pcf import (  # noqa: E402
    archive_file,
    best_split_key,
    build_continuation_map,
    build_split_options,
    default_split_distance,
    derive_welds,
    find_project_root,
    is_sheet_pcf,
    load_config,
    log_to_wiki,
    options_are_trivial,
    recommend_option,
    save,
    save_config,
    split_by_distance,
    split_by_key,
    working_dir_for,
)

MODES = ("none", "key", "distance", "hybrid")


def _scheme_for(mode: str, args, config, docs, decided_by: str) -> dict:
    """Materialise a scheme dict for a mode the CLI or project chose."""
    distance = args.distance
    if distance is None and config is not None:
        distance = config.split_distance
    if mode == "none":
        return {"type": "none", "decided_by": decided_by}
    if mode == "distance":
        return {"type": "distance", "distance": distance,
                "decided_by": decided_by}
    key = args.key.strip().upper() if args.key else None
    if mode == "key":
        key = key or (config.split_key if config else None) \
            or best_split_key(docs)
        if not key:
            raise SystemExit("no grouping key found for --split key -- "
                             "pass --key or use --split distance")
        return {"type": "key", "key": key, "decided_by": decided_by}
    # hybrid
    key = key or (config.spool_key if config else None) \
        or (config.split_key if config else None) or best_split_key(docs)
    if not key:
        raise SystemExit("no spool key found for --split hybrid -- pass "
                         "--key (e.g. --key SPOOL-IDENTIFIER)")
    return {"type": "hybrid", "key": key, "distance": distance,
            "decided_by": decided_by}


def _cli_mode(args) -> str | None:
    """The split mode named on the command line, if any."""
    if args.split is not None:
        return args.split
    if args.key:
        return "key"
    if args.distance is not None:
        return "distance"
    return None


def _decide_scheme(args, config, docs) -> dict:
    """Walk the decision ladder. Type 'menu' means present the options."""
    mode = _cli_mode(args)
    if mode is not None:
        return _scheme_for(mode, args, config, docs,
                           "express" if args.express else "cli")
    if config is not None:
        mode = config.split_mode
        if mode is None and config.split_key:
            mode = "key"  # legacy configs predate split_mode
        if mode is not None:
            if mode not in MODES:
                raise SystemExit(f"project.json split_mode {mode!r} is not "
                                 f"one of {', '.join(MODES)}")
            return _scheme_for(mode, args, config, docs, "project")
    return {"type": "menu", "decided_by": "survey"}


def _scheme_from_option(option: dict, decided_by: str) -> dict:
    mode = option["id"]
    if mode == "none":
        return {"type": "none", "decided_by": decided_by}
    if mode == "key":
        return {"type": "key", "key": option["key"], "decided_by": decided_by}
    if mode == "distance":
        return {"type": "distance", "distance": option.get("distance"),
                "decided_by": decided_by}
    return {"type": "hybrid", "key": option["spool_key"],
            "distance": option.get("distance"), "decided_by": decided_by}


def _split(doc, scheme):
    if scheme["type"] == "key":
        return split_by_key(doc, scheme["key"])
    distance = scheme.get("distance")
    if distance is None:
        distance = default_split_distance(doc.units_coords)
    return split_by_distance(doc, distance)


def _render_overrides(scheme) -> dict:
    """Hybrid renders carry the spool key so sheets get labels + F.W. tags."""
    if scheme["type"] == "hybrid":
        return {"spool_key": scheme["key"]}
    return {}


_NTS_RANGE_ERROR = "not-to-scale targets must be finite and satisfy 0 < nts-min-mm <= nts-max-mm"


def _valid_nts_range(minimum: float | None, maximum: float | None) -> bool:
    return (all(math.isfinite(value) and value > 0
                for value in (minimum, maximum) if value is not None)
            and (minimum is None or maximum is None or minimum <= maximum))


def _check_render_scale(path: Path, overrides: dict) -> None:
    options = resolve_render_options(path, overrides)
    if options.not_to_scale and not _valid_nts_range(options.nts_min_mm, options.nts_max_mm):
        raise SystemExit(f"{path.name}: {_NTS_RANGE_ERROR}")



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


def _persist_scheme(root, config, scheme) -> list[str]:
    """Record an applied choice as the job policy; returns what changed."""
    if root is None or config is None:
        return []
    changed = []
    mode = scheme["type"]
    if config.split_mode != mode:
        config.split_mode = mode
        changed.append(f"split_mode={mode}")
    if mode == "key" and config.split_key != scheme["key"]:
        config.split_key = scheme["key"]
        changed.append(f"split_key={scheme['key']}")
    if mode == "hybrid" and config.spool_key != scheme["key"]:
        config.spool_key = scheme["key"]
        changed.append(f"spool_key={scheme['key']}")
    if mode in ("distance", "hybrid") and scheme.get("distance") is not None \
            and config.split_distance != scheme["distance"]:
        config.split_distance = scheme["distance"]
        changed.append(f"split_distance={scheme['distance']:g}")
    if changed:
        save_config(root, config)
        how = scheme["decided_by"]
        if how == "express":
            how = "express -- user named the split, analysis pass skipped"
        log_to_wiki(root, "split policy: " + ", ".join(changed)
                    + f" (decided by {how}, persisted by process_pcf)")
    return changed


def _print_menu(options, rec, total_comps, n_files, tmin, tmax) -> None:
    print(f"{n_files} master file(s), {total_comps} components -- four split "
          f"options (soft target {tmin}-{tmax} components/drawing, user can "
          "override):")
    for o in options:
        details = {
            "none": "full-file render (common PCF use pattern)",
            "key": f"one sheet per {o.get('key')}",
            "distance": ("split at separation distance "
                         f"{o['distance']:g}" if o.get("distance")
                         else "split at the default separation distance"),
            "hybrid": ("distance sheets + spool labels + "
                       f"{o.get('field_welds', 0)} field weld(s) declared "
                       "between spools"),
        }[o["id"]]
        print(f"  {o['option']}. {o['id']:<9} {o['drawings']:>5} drawing(s)  "
              f"avg {o['avg_components']:g} comps/drawing  {details}")
    ids = {o["id"] for o in options}
    if "key" not in ids:
        print("  (no coherent grouping key in these files -- options 2 and 4 "
              "are unavailable)")
    print(f"recommended: option {rec['option']} ({rec['id']}) -- {rec['reason']}")
    print("ask the user which option they want, then re-run with "
          "--split <none|key|distance|hybrid> [--key K] [--distance D] --apply")
    print("also tell the user: on a job whose split they already know, they "
          "can say so up front and skip this pass entirely (--express) -- "
          "faster, but nobody sees these numbers first")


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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--split", choices=list(MODES), metavar="MODE",
                        help="split option: none (full-file render), key "
                             "(one sheet per grouping value), distance "
                             "(geometric sheets), hybrid (distance sheets + "
                             "spool labels + field welds between spools)")
    parser.add_argument("--key", metavar="KEY",
                        help="grouping attribute (implies --split key; with "
                             "--split hybrid it is the spool label key)")
    parser.add_argument("--distance", type=float, metavar="D",
                        help="separation distance in native units (implies "
                             "--split distance unless --split says otherwise)")
    parser.add_argument("--target", metavar="MIN-MAX",
                        help="soft components-per-drawing target used to rank "
                             "the options (default 10-20, or project.json "
                             "target_min/max_components)")
    parser.add_argument("--apply", action="store_true",
                        help="write sheets that need splitting (files that "
                             "need no split always render)")
    parser.add_argument("--express", action="store_true",
                        help="the user already chose the split -- skip the "
                             "analysis pass entirely and go straight to "
                             "split+render. Requires a mode on the command "
                             "line and implies --apply. Only for an explicit "
                             "instruction to skip the analysis")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="machine-readable output")
    parser.add_argument("--out-dir", metavar="DIR",
                        help="sheet folder (default: project working/)")
    scale_group = parser.add_mutually_exclusive_group()
    scale_group.add_argument("--to-scale", dest="not_to_scale", action="store_false",
                             help="render true to scale for this run")
    scale_group.add_argument("--not-to-scale", dest="not_to_scale", action="store_true",
                             help="force schematic rendering for this run")
    parser.set_defaults(not_to_scale=None)
    parser.add_argument("--nts-min-mm", type=float, metavar="MM",
                        help="minimum visual pipe/nipple length in schematic mode")
    parser.add_argument("--nts-max-mm", type=float, metavar="MM",
                        help="maximum visual pipe run length in schematic mode")
    add_render_style_flags(parser)
    args = parser.parse_args(argv)
    if args.not_to_scale is not False and not _valid_nts_range(
            args.nts_min_mm, args.nts_max_mm):
        parser.error(_NTS_RANGE_ERROR)
    if args.split == "none" and (args.key or args.distance is not None):
        raise SystemExit("--split none renders whole files; it takes no "
                         "--key or --distance")
    if args.split == "key" and args.distance is not None:
        raise SystemExit("--split key uses --key, not --distance")
    if args.split == "distance" and args.key:
        raise SystemExit("--split distance uses --distance, not --key")
    if args.split is None and args.key and args.distance is not None:
        raise SystemExit("--key and --distance together only make sense with "
                         "--split hybrid")
    if args.express and _cli_mode(args) is None:
        # Express means "the user named the scheme, don't measure the
        # alternatives". With no scheme on the command line there is nothing
        # to be express about -- falling back to project.json or the
        # recommendation would be exactly the guess this flag disclaims.
        raise SystemExit("--express needs the split named on the command "
                         "line: --split none|key|distance|hybrid [--key K] "
                         "[--distance D]. Without one, drop --express and "
                         "run the analysis pass.")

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
    apply = args.apply or args.express \
        or bool(config.auto_split if config else False)
    tmin, tmax = _parse_target(args.target, config)

    docs = [(source, load_or_exit(source)) for source in sources]
    scheme = _decide_scheme(args, config, docs)

    if scheme["type"] == "menu":
        distance = args.distance if args.distance is not None else (
            config.split_distance if config else None)
        options = build_split_options(docs, distance)
        rec = recommend_option(options, tmin, tmax)
        if options_are_trivial(options, len(docs)):
            # No grouping key and every file is one connected group: all
            # options are the same drawing set, nothing to ask.
            scheme = {"type": "none", "decided_by": "trivial"}
        elif apply:
            scheme = _scheme_from_option(
                next(o for o in options if o["id"] == rec["id"]), "auto")
            if not args.as_json:
                print(f"auto_split on -- applying recommended option "
                      f"{rec['option']} ({rec['id']}): {rec['reason']}")
        else:
            total_comps = sum(len(doc.real_components()) for _, doc in docs)
            out = {
                "status": "needs_decision",
                "target_components_per_drawing": [tmin, tmax],
                "options": options,
                "recommendation": rec,
                "files": [{"file": str(source),
                           "components": len(doc.real_components())}
                          for source, doc in docs],
                "express_hint": (
                    "tell the user this analysis pass is skippable: when "
                    "they already know the split they want, saying so up "
                    "front lets a job run as one --express command. They "
                    "trade away seeing these drawing counts first."),
            }
            if args.as_json:
                print(json.dumps(out, indent=2))
            else:
                _print_menu(options, rec, total_comps, len(docs), tmin, tmax)
            return 0

    if not args.as_json:
        bits = {
            "none": "no split (full-file render)",
            "key": f"key {scheme.get('key')}",
            "distance": f"distance {scheme.get('distance') or 'default'}",
            "hybrid": (f"hybrid: distance {scheme.get('distance') or 'default'}"
                       f", spools by {scheme.get('key')}"),
        }[scheme["type"]]
        print(f"split scheme: {bits} (decided by {scheme['decided_by']})")
        if scheme["decided_by"] == "express":
            print("express: analysis pass skipped at the user's instruction "
                  "-- the other three options were never measured")

    status = "ok"
    file_reports = []
    overrides = _render_overrides(scheme)
    overrides.update(render_style_overrides(args))
    # Rendering flags are per invocation, not part of the persisted split policy.
    overrides.update({name: value for name, value in (
        ("not_to_scale", args.not_to_scale),
        ("nts_min_mm", args.nts_min_mm),
        ("nts_max_mm", args.nts_max_mm),
    ) if value is not None})
    # Everything this run will render: (target path, document, report entry,
    # print prefix). Collected before anything is drawn because a continuation
    # callout has to name the *next drawing*, and which drawing that is cannot
    # be known from one sheet -- it is a fact about the whole set.
    jobs: list[tuple[Path, object, dict, str]] = []
    for source, doc in docs:
        report = {"file": str(source)}
        file_reports.append(report)

        result = None if scheme["type"] == "none" else _split(doc, scheme)
        if result is None or len(result.parts) == 1:
            _check_render_scale(source, overrides)
            report["sheet_count"] = 1
            report["action"] = "rendered"
            jobs.append((source, doc, report, f"{source.name}: one sheet -- "))
            continue

        report["sheet_count"] = len(result.parts)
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

        for target, _value in targets:
            _check_render_scale(target, overrides)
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
            how = {"key": f"by {scheme.get('key')}",
                   "distance": "by distance",
                   "hybrid": f"by distance with spool labels and field welds "
                             f"({scheme.get('key')})"}[scheme["type"]]
            log_to_wiki(file_root, f"split `{source.name}` {how} into "
                        f"{len(written)} sheets ("
                        + ", ".join(f"`{w.name}`" for w in written[:12])
                        + (", ..." if len(written) > 12 else "")
                        + ") -- derived files; CSV exports come from the sheets")

        report["action"] = "split_and_rendered"
        # Render the in-memory parts directly -- re-parsing the sheet files
        # we just wrote would double the parse cost for nothing (the saved
        # bytes ARE these documents; the parser is lossless).
        for entry, target, part in zip(report["sheets"], written, result.parts):
            jobs.append((target, part, entry, "  "))

    # Resolve every sheet's continuations against the rest of the set, then
    # render. The drawing name a continuation prints is the next SHEET, which
    # is why this cannot happen one file at a time.
    cont_map = build_continuation_map([(t.stem, d) for t, d, _e, _p in jobs])
    for target, part, entry, prefix in jobs:
        overrides_here = dict(overrides)
        overrides_here["continuations"] = cont_map.get(target.stem, [])
        try:
            render_result, paths = render_artifacts(part, target, overrides_here)
        except ValueError as exc:
            raise SystemExit(f"{target.name}: {exc}") from None
        entry["warnings"] = list(render_result.warnings)
        entry["artifacts"] = _artifact_names(paths)
        entry["continuations"] = [
            {"drawing": c.drawing, "reference": c.reference,
             "point": list(c.point)}
            for c in render_result.continuations
        ]
        if not args.as_json:
            conts = (f", {len(render_result.continuations)} continuation(s)"
                     if render_result.continuations else "")
            print(f"{prefix}rendered {paths[0].name} "
                  f"({len(render_result.welds)} welds{conts})")
            for warning in render_result.warnings:
                print(f"  {target.name}: warning: {warning}")

    # An applied choice becomes the job policy so later sessions skip the
    # menu entirely. Trivial no-split decisions are NOT persisted -- new
    # files with real spools must still get the menu.
    if status == "ok" and scheme["decided_by"] in ("cli", "auto", "express"):
        changed = _persist_scheme(root, config, scheme)
        if changed and not args.as_json:
            print("saved to project.json: " + ", ".join(changed))

    # The pipeline usually ends a job, which is exactly where a zip gets
    # invented. Close every run by naming the deliverable (this folder
    # tree) and flagging any archive that has appeared in it.
    if args.as_json:
        strays = workspace_guard(root)
        print(json.dumps({
            "status": status,
            "scheme": {k: v for k, v in scheme.items() if k != "candidates"},
            "files": file_reports,
            "deliverable": str(root) if root else None,
            "deliverable_form": "folder tree -- never zip it, never offer a "
                                "zip; give the user this path",
            "stray_archives": [str(p) for p in strays],
        }, indent=2))
    else:
        if status == "needs_confirmation":
            print("nothing was written -- confirm with the user, then re-run "
                  "with --apply (or persist auto_split on)")
        print_workspace_guard(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
