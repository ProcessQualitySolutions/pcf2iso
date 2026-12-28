# pcf2iso -- pipe spool manipulation and isometric rendering skill

*Developed by the [qcdatabase.ai](https://qcdatabase.ai) team.*

An AI-agent skill (Claude Code / Agent SDK) plus a standalone Python
library for the pipe fabrication industry: parse, inspect, split, merge,
and render **Piping Component Files (PCF)** -- the spool exchange format
produced by Plant 3D, SmartPlant, Revit/CADmep exporters, and Isogen-class
systems -- into single-line isometric PDF drawings with captured weld
positions.

Built as a rules-based replacement for legacy Isogen rendering pipelines:
deterministic Python geometry instead of an enterprise license, audited
against the Hexagon PCF V13/V15 Reference Guide, with an AI agent driving
the workflow.

![Example isometric rendered by pcf2iso](docs/example-isometric.png)

*100% synthetic piping isometric rendered by `pcf2iso` (`tabloid`, default `classic` theme) with weld dots, native PCF `FLOW-ARROW`, isometric dimensions, Bill of Materials, cut list, and title block.*

## What it does

- **PCF V13/V15 standard compliance** -- audited against the Hexagon PCF
  Reference Guide (`references/pcf_standard_audit.md`): handles V15
  `MATERIAL-IDENTIFIER` blocks, `MATERIAL-LIST EXCLUDE` /
  `NOT-ON-MATERIAL-LIST`, uncoded component omission, pulled bends
  (`SKEY PB` counted as pipe length, not elbows), set-on tees (`TESO`),
  `SAFETY-DISC` (`SKEY RD`) symbols, connectivity-oriented `CAP` domes,
  V15 mitre/specialty weld SKEYs, and `ERECTION-ITEM` / `OFFSHORE-ITEM`
  triggers.
- **Native PCF flow direction** -- parses and renders standard PCF
  `FLOW-ARROW` information items (`CO-ORDS`, `SKEY FLOW`, `FLOW 1|2|3`)
  and component-level `FLOW 1|2|3` attributes on valves, filters, safety
  discs, and instruments (single inline or parallel offset arrow for
  forward/reverse, opposing double arrow for bi-directional) without
  creating bogus BOM rows or welds.
- **Deterministic cut lengths** -- `END-POINT` arithmetic with explicit
  weld gap accounting, PCF overrides (`CUT-PIECE-LENGTH` /
  `CUT-PIECE-ALLOWANCE`), pulled-bend arc lengths, per-end adjacency
  descriptions, and branch/olet positions along each piece.
- **Source auditing** -- the workspace points at the CAD-managed export
  folder (read-only), snapshots originals unaltered into `source/`, and
  `check_source.py` diffs file list + content (fast) to catch re-exports.
- **Split** a PCF four ways -- not at all, into `_SPL_<value>` sheets by a
  grouping key (`SPOOL-IDENTIFIER`, line number), into `_SHT_N` sheets by
  separation distance, or **hybrid**: the distance sheets with spool
  labels drawn on each drawing and every inter-spool weld declared a
  field weld (`F.W.` on the sheet, `Field Weld` in the welds CSV).
  `process_pcf.py` presents all four with predicted drawing counts and
  average components per drawing (soft target 10-20) before writing
  anything -- or skips that analysis pass entirely with `--express` when
  the user already knows which split they want. Splits at any weld or
  coordinate too; **merge** PCFs with materials reconciliation and
  `NOT ADJACENT` warnings.
- **Render** single-line isometric PDFs: true-isometric projection (with
  flat 45-degree runs skewed ~10 degrees off vertical so they do not draw
  on top of risers), not-to-scale by default (visual spans aim for a
  readable range while cut lengths and dimensions stay true), user-chosen
  north axis and view quadrant, per-type fitting symbols, square leadered
  callouts for material items and cut pieces, weld dots, BOM, cut list,
  jacketed-piping underlay (`--jacket`), company logo, quality notes, and
  optional production styling flags (`--sheet-theme`, `--bom-side`,
  `--ink-color`, `--color-cad-layers`, `--weld-mark-style`,
  `--heavy-dim-arrows`, `--hide-weld-summary`, `--hide-cut-table`).
  BOM and cut list are also dumped to CSV with
  `UNIQUE-COMPONENT-IDENTIFIER` columns for tracking systems.
- **Continuation callouts** -- where piping runs off a sheet, an arrow
  along the run plus a block naming **the next rendered drawing** and the
  hand-off point's plant N/E/EL coordinates, resolved across the full
  render set.
- **Dimensional callouts** -- inferred from fabricator landmarks (ell
  centers, tee/olet centerlines, flange faces, valve centerlines, cap
  ends), sheared onto the isometric plane, with off-axis runs decomposed
  into dashed offset rectangles/cuboids. Persisted to an editable
  `.dims.json` sidecar for human override, stable across re-renders.
- **Weld capture & Zipmap JSON 1.1** -- every weld's provisional number,
  type (shop/field/field-fit), joint, NPS, and page x/y (mm) captured
  during the render pass and written to CSV, plus opt-in `--zipmap` export
  (`render_iso.py --zipmap`) emitting a self-contained `zipmap_json: "1.1"`
  payload (150 DPI PNG, single-page PDF, title-block/BOM/cut-list
  `extracted_data`, and point map items with stable `bim_component_id`)
  for atomic upload to [qcdatabase.ai](https://qcdatabase.ai). After
  upload, `scripts/reconcile_zipmap.py` syncs auto-numbered labels back
  into the `.zipmap.json` (recording `qcdb_sync` provenance) and optionally
  emits a flat `--emit-label-map` JSON for downstream weld logs/NDE tools.
  Weld *identity* stays in the tracking system via `map_item_id` pull-back
  and 3D revision reconciliation.
- **Zip-free outputs, enforced** -- the deliverable is always the
  workspace folder tree, never an archive, guarded by `check_source.py`,
  `validate_pcf.py`, and the Claude Code PreToolUse hook
  `hooks/no_zip_guard.py`.
- **Synthetic training / benchmark simulation (`--sim-*`)** -- optional
  non-PCF visual simulation flags (`--sim-flow-arrows`,
  `--sim-continuations`, `--sim-pipe-supports`, `--sim-insulation`,
  `--sim-blank-bom`, `--sim-clutter`, `--sim-distractors`,
  `--sim-redlines`, `--sim-iso-grid`, `--sim-hide-weld-symbols`) used by
  [weldpoint.ai](https://weldpoint.ai) / `SpoolLab` to train and benchmark
  vision models without ever violating PCF compliance or altering ground
  truth. **Do not enable `--sim-*` flags on production shop drawings.**

## Quick start

```bash
pip install fpdf2                      # only dependency, only for PDFs
python scripts/init_project.py job1 --src-dir customer/Isometrics \
    --project "UNIT 4" --job 4711      # or omit job1 for Isometrics/pcf2isometric
python scripts/check_source.py --project job1 --pull    # snapshot originals
python scripts/split_stats.py job1/source/         # read-only four-option stats
python scripts/process_pcf.py job1/source/ --split hybrid --apply  # one run
python scripts/process_pcf.py job1/source/ --express --split hybrid \
    --key SPOOL-IDENTIFIER                         # skip the stats entirely
python scripts/pcf_info.py job1/source/            # per-file reconnaissance
python scripts/split_by_key.py job1/source/        # manual survey of split keys
python scripts/split_by_distance.py job1/source/line12.pcf --spool-key SPOOL-IDENTIFIER
python scripts/render_iso.py job1/source/ --quadrant NE
python scripts/render_iso.py job1/source/ --zipmap --zipmap-schema-id <SCHEMA_UUID>
python scripts/reconcile_zipmap.py job1/drawings/line12.zipmap.json upload_resp.json \
    --in-place --emit-label-map job1/labels.json
python scripts/cut_lengths.py job1/source/ --csv job1/cuts.csv
python scripts/split_pcf.py job1/source/line12.pcf --at weld:7 --names shop,field
```

See `SKILL.md` for the agent-facing manual and `references/` for the
format, rendering, dimensioning, workspace, and PCF standard compliance
audit (`references/pcf_standard_audit.md`).

## Packaging

```bash
python package.py        # -> pcf2isometric.skill (zip with everything under pcf2isometric/)
```

## Tests & CI

```bash
pip install pytest fpdf2
python -m pytest
```

The test suite (**332 tests**, automated via GitHub Actions in
`.github/workflows/test.yml`) covers byte-identical PCF round-tripping
(verified against 752 production PCF exports), Hexagon PCF V13/V15
compliance regressions (`tests/test_pcf_compliance.py`), native flow
direction (`tests/test_flow_direction.py`), classic client defaults &
multi-exporter dialects (`tests/test_client_invariants.py`), and
end-to-end `.skill` packaging (`tests/test_skill_package.py`).

MIT license.

## Repository

[github.com/ProcessQualitySolutions/pcf2iso](https://github.com/ProcessQualitySolutions/pcf2iso)
