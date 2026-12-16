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
- **Split** a PCF four ways -- not at all, into `_SPL_<value>` sheets by a
  grouping key (SPOOL-IDENTIFIER, line number), into `_SHT_N` sheets by
  separation distance, or **hybrid**: the distance sheets with spool
  labels drawn on each drawing and every inter-spool weld declared a
  field weld ("F.W." on the sheet, "Field Weld" in the welds CSV).
  `process_pcf.py` presents all four with predicted drawing counts and
  average components per drawing (soft target 10-20) before writing
  anything -- or skips that analysis pass entirely with `--express` when
  the user already knows which split they want, taking a job from PCFs to
  finished drawings in a single command. Splits at any weld or coordinate too (mid-pipe cuts create
  two pipes with new END-POINTs); **merge** PCFs with materials
  reconciliation and NOT ADJACENT warnings. Sheets are derived files:
  excluded from the source audit, and CSV exports come from the sheets.
- **Render** single-line isometric PDFs: true-isometric projection (with
  flat 45-degree runs skewed ~10 degrees off vertical so they do not draw
  on top of the risers), not-to-scale by default (visual spans aim for a
  readable range, with a short-valve fitting pass and a visible review note
  if space remains tight; the numbers always stay true), user-chosen north axis
  and view quadrant, per-type fitting symbols, one square leadered callout
  style for both material items and pipe cut pieces, weld dots, BOM, cut
  list, table-overflow
  "split this sheet" warning, company logo, quality-requirement notes.
  BOM and cut list are also dumped to CSV with
  UNIQUE-COMPONENT-IDENTIFIER columns for meshing with tracking systems.
- **Continuation callouts** -- where the piping runs off a sheet, an arrow
  along the run plus a block naming **the next rendered drawing** (not the
  next spool, which is all the PCF knows) and the hand-off point's plant
  N/E/EL coordinates. Resolved by cross-matching every sheet in the render
  set, so it works for spool splits, distance splits and multi-spool sheets
  alike.
- **Dimensional callouts** -- inferred from fabricator landmarks, biased to
  the points a fitter lays out to: ell centers and tee/olet centerlines
  first, then flange faces, valve centerlines and cap ends; pipe and
  fitting weld ends only when genuinely open. Off-axis runs decompose into
  dashed offset rectangles/cuboids. Drawn isometrically -- the value's own
  glyphs are sheared onto the callout's plane -- and placed the three
  standard ways: breaking the dimension line, leadered off it, or with the
  arrows outside the goalposts when the span is too short to hold them.
  Persisted to an editable `.dims.json` sidecar for human override, stable
  across re-renders.
- **Weld capture** -- every weld's provisional number, type
  (shop/field/field-fit), joint, NPS, and page x/y (mm) captured during the
  render pass and written to CSV, plus a canvas-pixel scaler for weld-map
  upload via MCP to QC systems such as [qcdatabase.ai](https://qcdatabase.ai);
  the same data can also feed zipmap creation when the zipmap skill is
  available. Weld
  *identity* stays in the tracking system: a pull-back records each weld's
  `map_item_id` back into the CSV, and a revision reconciler carries that id
  forward by 3D position across re-renders.

- **Zip-free outputs, enforced** -- the deliverable is always the
  workspace folder tree, never an archive, and the tools check rather
  than trust: `init_project.py`, `process_pcf.py` and `render_iso.py`
  print the deliverable path and "do not zip it"; `check_source.py`
  sweeps the workspace and the CAD folder for archives and reports each
  as a problem; `validate_pcf.py` exits non-zero on one; and
  `hooks/no_zip_guard.py` is a Claude Code PreToolUse hook that denies
  the archiving command outright. If a sandboxed session genuinely had
  to hand the workspace back as a zip (its only download channel),
  `unpack_workspace.py` restores the tree in place: skips identical
  files, archives changed ones instead of overwriting, `--delete-zip`
  removes the transport zip.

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

## Repository

[github.com/ProcessQualitySolutions/pcf2iso](https://github.com/ProcessQualitySolutions/pcf2iso)
