# pcf -- pipe spool manipulation and isometric rendering skill

*Developed by the [qcdatabase.ai](https://qcdatabase.ai) team.*

An AI-agent skill (Claude Code / Agent SDK) plus a standalone Python
library for the pipe fabrication industry: parse, inspect, split, merge,
and render **Piping Component Files (PCF)** -- the spool exchange format
produced by Plant 3D, Revit exporters, and Isogen-class systems -- into
single-line isometric PDF drawings with captured weld positions.

Built as a rules-based replacement for the abandoned Bentley/Alias Isogen
rendering pipeline: deterministic Python geometry instead of an enterprise
license, with an AI agent driving the workflow.

## What it does

- **Deterministic cut lengths** -- END-POINT arithmetic with explicit weld
  gap accounting, PCF overrides (CUT-PIECE-LENGTH/-ALLOWANCE), per-end
  adjacency descriptions, and branch/olet positions along each piece.
- **Source auditing** -- the workspace points at the CAD-managed export
  folder (read-only), snapshots originals unaltered into `source/`, and
  `check_source.py` diffs file list + content (fast) to catch re-exports.
- **Split** a PCF into `_SHT_N` sheets by separation distance (deterministic
  grouping, check-before-render), or at any weld or coordinate (mid-pipe
  cuts create two pipes with new END-POINTs); **merge** PCFs with materials
  reconciliation and NOT ADJACENT warnings. Sheets are derived files:
  excluded from the source audit, and CSV exports come from the sheets.
- **Render** single-line isometric PDFs: true-isometric projection,
  not-to-scale by default (visual spans clamped into a readable range,
  NOT TO SCALE stamp; numbers always stay true), user-chosen north axis
  and view quadrant, per-type fitting symbols, square material callouts,
  in-place pipe cut labels, weld dots, BOM, cut list, table-overflow
  "split this sheet" warning, company logo, quality-requirement notes.
  BOM and cut list are also dumped to CSV with
  UNIQUE-COMPONENT-IDENTIFIER columns for meshing with tracking systems.
- **Dimensional callouts** -- inferred from fabricator landmarks (ell
  centers, flange faces, branch centerlines), persisted to an editable
  `.dims.json` sidecar for human override, stable across re-renders.
- **Weld capture** -- every weld's provisional number, type
  (shop/field/field-fit), joint, NPS, and page x/y (mm) captured during the
  render pass and written to CSV, plus a canvas-pixel scaler for weld-map
  upload to QC systems such as [qcdatabase.ai](https://qcdatabase.ai). Weld
  *identity* stays in the tracking system: a pull-back records each weld's
  `map_item_id` back into the CSV, and a revision reconciler carries that id
  forward by 3D position across re-renders.

## Quick start

```bash
pip install fpdf2                      # only dependency, only for PDFs
python scripts/init_project.py job1 --src-dir customer/Isometrics \
    --project "UNIT 4" --job 4711      # or omit job1 for Isometrics/pcf2isometric
python scripts/check_source.py --project job1 --pull    # snapshot originals
python scripts/process_pcf.py job1/source/         # decide split scheme + plan
python scripts/process_pcf.py job1/source/ --apply # split + render + CSVs, one run
python scripts/pcf_info.py job1/source/            # per-file reconnaissance
python scripts/split_by_key.py job1/source/        # manual survey of split keys
python scripts/split_by_distance.py job1/source/line12.pcf   # geometric fallback
python scripts/render_iso.py job1/source/ --quadrant NE
python scripts/cut_lengths.py job1/source/ --csv job1/cuts.csv
python scripts/split_pcf.py job1/source/line12.pcf --at weld:7 --names shop,field
```

See `SKILL.md` for the agent-facing manual and `references/` for the
format, rendering, dimensioning, and workspace specifications.

## Packaging

```bash
python package.py        # -> pcf.skill (zip with everything under pcf/)
```

## Tests

```bash
pip install pytest fpdf2
python -m pytest
```

The parser round-trips byte-identically (verified against 752 production
PCF exports); the example spool in `examples/` doubles as the test fixture.

MIT license.
