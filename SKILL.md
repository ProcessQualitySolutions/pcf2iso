---
name: pcf2isometric
description: >-
  Parse, inspect, split, merge, and render Piping Component Files (PCF) --
  the pipe-fabrication spool format exported by Plant 3D, Revit tools, and
  Isogen-class systems. Use when the user works with .pcf files or pipe
  spools: computing deterministic cut lengths with weld gaps, auditing a
  CAD export folder for revised files, splitting a line into sheets by a
  grouping attribute (SPOOL-IDENTIFIER, line number), by separation
  distance, or into shop/field spools, merging spools with
  adjacency checks, generating single-line isometric PDF drawings
  (not-to-scale by default; north direction, logo, BOM, cut list, quality
  notes), adding/overriding dimensional callouts, or capturing weld x/y
  positions (with UNIQUE-COMPONENT-IDENTIFIERs) for weld-map upload to QC
  systems. Bundles the pcf Python library; only PDF output needs fpdf2.
license: MIT
---

# PCF -- pipe spool manipulation and isometric rendering

A PCF file *is* the spool: components with real 3D coordinates, materials,
and welds. These tools treat it as the single source of truth, do all
geometry deterministically in Python (never estimate a number an agent
could compute), and regenerate every derived artifact -- isometric PDF,
weld-position CSV, dimension sidecar -- together, in one process.

*Built in the spirit of the weldb skill by qcdatabase.ai.*

## Context safety -- hard rules

A production PCF export can run to tens of thousands of lines; pulling one
into the conversation has crashed sessions before. These rules are not
optional:

- **Never load a whole .pcf into context** -- no full-file Read, no cat,
  no line-by-line walk. Every question (units, spools, welds, open ends,
  split schemes) has a script that answers it in milliseconds per file.
- If you genuinely must look at raw text -- a parse failure, an unknown
  dialect -- read **at most the first 200 lines** (Read with a limit).
  The header, units, first components, and the grouping attributes they
  carry are all visible there; that is enough to orient, then go back to
  the scripts.
- The standard path is **one trigger pull**: `process_pcf.py` decides the
  split, splits, renders, and writes every CSV in a single process. You
  read its summary, never the files.

## Learn the format first

Read the relevant reference before working on unfamiliar ground:

| file | covers |
|---|---|
| `references/pcf_format.md` | PCF records, units, SKEYs, the three weld dialects, cut-length rules |
| `references/render_spec.md` | projection, north/quadrant, symbol table, weld position capture |
| `references/dimensioning.md` | landmark inference and the dims.json override contract |
| `references/project_spec.md` | workspace folders, project.json, archive + wiki rules |
| `references/design_philosophy.md` | why determinism/losslessness are non-negotiable |

Worked examples live in `examples/` (a small spool plus its split halves);
they are also the pytest fixtures, so they always work.

## Scripts

Every script has `--help`, accepts files or directories, and exits non-zero
on failure. Bootstrap is automatic (each script adds the bundled `src/` to
its path -- no pip install).

| script | purpose |
|---|---|
| `scripts/init_project.py` | create a workspace (source/, working/, drawings/, project.json, wiki.md); `--src-dir` points it at the CAD export folder |
| `scripts/check_source.py` | the source audit: diff the CAD src folder against source/ (file list + content, fast); `--pull` snapshots new/changed files in |
| `scripts/pcf_info.py` | reconnaissance: units, pipelines, spools, component tally, weld counts, open ends |
| `scripts/process_pcf.py` | **the one-shot pipeline**: decide the split scheme (survey), split, render, export all CSVs in one process; at most two invocations per job (plan, then `--apply`) |
| `scripts/cut_lengths.py` | deterministic cut list: point-distance lengths, weld gaps per end, branch positions |
| `scripts/split_by_key.py` | survey grouping attributes (spool id, line number) across whole folders in one fast pass, then split one sheet per value (`_SPL_<value>` sheets); the preferred split when a coherent key exists |
| `scripts/split_by_distance.py` | sheet check + split: groups further apart than the split distance become `_SHT_N` sheets; the geometric fallback when no grouping key exists |
| `scripts/split_pcf.py` | split at a weld (`--at weld:N`) or coordinate; parts auto-render as `_SHT_N` sheets |
| `scripts/merge_pcf.py` | merge files; item-code reconciliation; NOT ADJACENT warnings |
| `scripts/render_iso.py` | PCF -> isometric PDF + `_welds.csv` + `_bom.csv` + `_cuts.csv` + `.dims.json` |
| `scripts/validate_pcf.py` | structure/geometry lint; non-zero exit on errors (CI gate) |
| `scripts/weld_positions_to_canvas.py` | scale weld page positions to canvas pixels for weld-map upload |

## Standard workflow

1. **Set up once per job.** PCF exports usually live in a structured
   CAD/Autodesk resource folder -- never write into it. Ask the user where
   outputs should go: the default is a `pcf2isometric` workspace inside
   that folder (`init_project.py --src-dir <folder>` with no root
   argument); a user-selected folder anywhere else works too
   (`init_project.py <root> --src-dir <folder>`). If they pick a custom
   location, save the src-folder -> workspace mapping to your persistent
   memory -- the workspace is not discoverable from the PCF paths, and the
   next session must find it again. Also ask for plant north
   (`--north-axis`) and whether they want a company logo (`--logo`),
   drawing notes (`--note`, e.g. "PWHT required"), drawing properties
   (`--property KEY=VALUE`, e.g. line spec), and standing quality
   requirements; it all persists in project.json and is stamped on every
   drawing in the job (notes print as a numbered NOTES block on the sheet
   face; properties as a DRAWING PROPERTIES column in the title block).
   When the user says a logo, note, or property applies to all their work
   -- not just this job -- save it to your persistent memory and offer it
   as the default at the next project setup.
2. **Audit the source, then look.** `check_source.py --pull` snapshots the
   CAD folder's PCFs unaltered into `source/`; run it (without `--pull`
   first if you just want the report) at the start of every session -- it
   is the revision audit, a fast file-list + content diff that catches CAD
   re-exports. Then `pcf_info.py` on new files: check units, spool names,
   weld counts, and open ends. Surprises here mean bad exports -- run
   `validate_pcf.py` and tell the user what's wrong.
3. **Pull the trigger with `process_pcf.py`.** One command runs the whole
   job: `process_pcf.py source/ --json`. It walks the decision ladder
   (explicit `--key`/`--distance` -> the project's persisted `split_key`
   -> a survey of every attribute across all files -> distance fallback),
   splits, renders, and writes the welds/BOM/cuts CSVs in a single
   process. Files that come out as one sheet render immediately. Read the
   status and act:
   - `needs_decision` -- several plausible grouping keys disagree on
     granularity (spool-level vs line-level). Show the user the ranked
     candidates and sheet counts, ask which they want, re-run with
     `--key <choice> --apply`.
   - `needs_confirmation` -- a split is proposed but not yet authorized.
     Ask **"Would you like me to split this into N drawings?"**, then
     re-run with `--apply`. With project `auto_split` true it never
     stops here.
   - `ok` -- everything is rendered; present the drawings.
   A survey-decided key that gets applied is persisted as the job's
   `split_key` automatically, so later sessions are one invocation. The
   survey scores keys by *cohesion* (each value one connected island of
   piping -- the signature of a true spool/line key) and never proposes
   low-cohesion repeats like ITEM-CODE; unlabelled welds and gap
   couplings ride with their nearest connected neighbour, by geometry,
   not inference. The fine-grained tools (`split_by_key.py` survey/check,
   `split_by_distance.py`) remain for manual control, and a distance
   result full of single-component sheets means a key split was the right
   answer -- ask the user rather than shipping confetti.
4. **Manipulate in working/.** Splits and merges read from anywhere but
   write to `working/`, archive what they replace, and render immediately.
   Any split, for any reason, produces `_SHT_N` sheets: they are derived
   files, excluded from the source audit, and **every CSV export or upload
   comes from the sheets, never the master PCF**.
5. **Render and iterate.** `render_iso.py` produces the PDF; present it to
   the user. If the view reads badly, re-render with a different
   `--quadrant` rather than accepting overlapping runs. Drawings are
   schematic (NOT TO SCALE) by default -- see below.
6. **Dimensions are a dialogue.** The first render infers callouts from
   landmarks (ell centers, flange faces, branch centerlines). Dimensions
   draw with isometric skew -- leader bars and dimension lines follow the
   iso axes, and point pairs off those axes become dashed offset
   rectangles/cuboids with each leg dimensioned on the least-crowded side
   (`references/dimensioning.md`). When the user wants changes, edit
   `drawings/<stem>.dims.json` -- suppress, override text, move, or add
   manual entries -- and re-render. Never hand-edit the PDF; the sidecar
   is the record.
7. **Push welds to tracking.** `<stem>_welds.csv` has every weld's number,
   type (SW/FW/FFW), joint, NPS, page x/y, and the weld record's
   UNIQUE-COMPONENT-IDENTIFIER (`uci` column -- also in the BOM and cuts
   CSVs) so tracking-system rows mesh back to the exact CAD component. See
   "Uploading weld maps to QCDatabase.AI" below for the exact pipeline.
   When the drawing was split, upload from the `_SHT_N` sheets' CSVs.

## Cut lengths are arithmetic, not inference

`cut_lengths.py` reports |EP1-EP2| adjusted only by explicit PCF overrides
(CUT-PIECE-LENGTH, CUT-PIECE-ALLOWANCE). In the dominant Revit dialect the
1/16" root gaps are modelled as short "gap couplings", so geometry already
nets them out -- the per-end gap is still printed so nothing is silent. For
classic zero-length-weld exports, pass `--extra-gap`. If a user disputes a
length, show them the two END-POINTs and the gap report; do not adjust
numbers to match expectations.

## Splitting and merging

Three split tools, two derived-sheet name forms:

- **By key** (`split_by_key.py`): the preferred split. One sheet per
  distinct value of a grouping attribute (`--key SPOOL-IDENTIFIER`, a
  line-number field, or the pseudo-key `PIPELINE-REFERENCE` for one sheet
  per pipeline block). Run it with no `--key` to *survey* candidates
  across a whole folder in one pass. Components missing the key (bare
  welds, gap couplings) ride with their nearest connected neighbour.
  Sheets are named `<stem>_SPL_<value>.pcf` so the spool id is right in
  the filename. Deterministic; scales to hundreds of spools in seconds --
  splitting AND rendering an 89-spool master takes ~2 s.
- **By distance** (`split_by_distance.py`): the geometric fallback --
  components within the split distance (default 1 inch / 25 mm by units)
  stay together, groups further apart become separate `_SHT_N` sheets.
  Many single-component sheets in its check output means the distance
  scheme is wrong for that export; survey for a key instead.
- **At a point** (`split_pcf.py`): `--at weld:N` (numbers come from
  pcf_info.py or the rendered drawing) or `--at "x,y,z"` (native units;
  mid-pipe points cut the pipe into two pieces with new END-POINTs).
  Writes `_SHT_N` sheets.

Every split writes into working/. The `_SHT_N` / `_SPL_<value>` suffix is
how the tools know a file is a derived sheet: check_source.py excludes
them from the source audit (and flags one found in source/ or the CAD
folder as a problem), and CSV exports/uploads always come from the
sheets, never the master. Don't rename sheets to hide the suffix.

Merging warns NOT ADJACENT with the actual gap distance when models don't
touch -- relay that warning to the user, it usually means they picked the
wrong files. Unit mismatches refuse to merge.

## Not to scale by default

Drawings render schematic: each visual pipe/nipple span is clamped into a
readable range (8-70 mm on the page) and the sheet is stamped **NOT TO
SCALE** bottom-left. This is *rendering only* -- cut-piece lengths,
dimension callout values, BOM totals, and the weld CSV's world coordinates
are always computed from the true model and never change; only the picture
is stretched or compressed for readability. `render_iso.py --to-scale`
disables it for one render; `"not_to_scale": false` in project.json makes
true-scale the job default; `--nts-min-mm` / `--nts-max-mm` tune the range.
If a user asks why a short nipple looks long (or a long run looks short),
this is the answer -- point them at the printed dimensions.

## Always render on save

There is no supported path that writes a PCF without regenerating its
artifacts (split/merge `--no-render` is for bulk staging only, and the
batch must end with a render). If fpdf2 is missing, the PCF is still
written, then the command fails loudly -- install fpdf2 and re-render
before presenting results.

## Uploading weld maps to QCDatabase.AI

QCDatabase.AI map items live in an HTML5-canvas coordinate space: pixels of
the drawing's rendered image, origin TOP-LEFT, x right, y DOWN -- the same
convention as the PDF page, so the transform is one uniform scale. **PCF
welds are single POINT map items** (label + x_position/y_position); never
send a second corner -- rectangular extents are for .weldb boiler welds.

The pipeline, with the MCP tool at each step:

1. `upload_drawing` (or `upload_drawing_to_package` if the user names a
   package) with the rendered PDF. Ask about package filing and check for
   an existing revision (`list_drawings`) before uploading.
2. `get_drawing` on the new sheet id until `width`/`height` are non-null
   (the server renders the PDF to an image asynchronously).
3. `weld_positions_to_canvas.py <stem>_welds.csv --canvas-width <width>
   --canvas-height <height>` -- emits an `items` array already shaped for
   the API (label, x_position, y_position, notes) plus a `source` block per
   item with weld_type/joint/nps/pipeline/neighbors.
4. `list_map_item_schemas` -- pick the weld schema and build each item's
   `data` object from its `source` fields; controlled-list fields take the
   list item's `pseudo_code`.
5. `bulk_create_map_items(drawing_id, schema_id, items)` -- one call per
   drawing, atomic, max 500 items; strip the `source` blocks first.
6. **Pull the identity back** (below) so the CSV records each weld's
   `map_item_id`. Do this once the welds exist in the tracking system.

The sheet no longer draws numbered weld balloons -- only the physical weld
dots -- and `weld_positions_to_canvas.py` anchors map items to those dots.
Weld dots are fixed to geometry, so if welds look too crowded **in
QCDatabase**, that is the tracking system's layer to lay out (it owns the
balloons now); re-rendering will not move them. You can still improve
legibility of the *drawing* itself with a different `--quadrant` or paper
size, then re-run step 3 and re-create the items.

## Callout crowding -- semantic control

`balloon_spread` no longer touches welds. It now controls the **leadered
material callouts** -- the square item-number boxes on non-pipe items. Pipe
pieces are labelled in place with their cut-list name (e.g. `2A`) and never
move. The user asks in plain language; you translate to flags:

| user says | you run |
|---|---|
| "the item callouts are too crowded / spread them out" | `render_iso.py <files> --spread-welds` |
| "way too crowded" | `--spread-welds --spread-welds` |
| "too spread out, pack them closer together" | `render_iso.py <files> --pack-welds` |
| "reset the spacing" | `--balloon-spread 1.0` |

Each step multiplies/divides the factor by 1.35, clamps to 0.4-3.0, and is
**saved to project.json** -- the preference sticks for every future render
in that job. It only changes where the item-number boxes land; weld dots,
pipe labels, and the CSV positions used for the weld-map upload are all
fixed to geometry and do not change.

## Weld identity lives in the tracking system

Unlike `.weldb`, **this tool owns no weld identity**. The render's
`weld_number` is only a provisional file-order ordinal -- deterministic and
stable across re-renders of the *same* file, so it is safe to upload, but it
is not the weld's real number. The real, human-facing weld number (and its
QC status) live in the weld-tracking system and change there. Do not
renumber by hand or try to make the render match field numbering.

`_welds.csv` is the durable bridge between the two worlds. Its `world_x/y/z`
columns are the one identity that survives a re-render (file order, scale,
and quadrant can all change; the 3D position does not). Two scripts use it:

- **Pull-back** -- after upload, record each weld's tracking id into the CSV:
  1. `get_drawing(drawing_id)` -> pixel `width`.
  2. `list_map_items(drawing_id, schema_id)` -> save the JSON.
  3. `record_tracking_welds.py <stem>_welds.csv --map-items items.json
     --canvas-width <width>` -- matches each map item back to its row (by our
     uploaded label first, then nearest position) and writes `map_item_id`
     into the CSV. It reports welds with no map item (never uploaded) and map
     items with no row (added in the field). Only `map_item_id` is stored --
     the mutable number/status stay in the tracking system; fetch them live
     by id (`get_map_item`) when you need them, so the CSV never goes stale.

- **Revision** -- when the model changes and you re-render, carry identity
  forward with `reconcile_welds.py old/<stem>_welds.csv <stem>_welds.csv
  [--write]`. It joins the previous stamped CSV to the fresh one by
  `world_xyz` and reports **carried** (map_item_id preserved -- query the
  tracking system by id for current number/status before touching them),
  **added** (need a tracking number), and **removed** (retire their map item).
  Keep the prior `_welds.csv` (the working dir archives supersede) so a
  revision always has an old CSV to reconcile against. With `--write` it
  stamps the carried ids into the new CSV; re-run the pull-back afterwards to
  pick up any newly created map items for the added welds.

## Keep the wiki honest

Scripts log their own actions to `wiki.md`. Add an entry whenever you make
a judgement call (chose a split point, resolved an item-code collision,
suppressed a dimension) -- the wiki is how the next session reconstructs
why the working files look the way they do.

## Prefer one process over many

Pass many files to one invocation (`process_pcf.py source/ --apply`,
`render_iso.py working/*.pcf`) instead of looping. Use `--json` outputs
(`process_pcf.py --json`, `pcf_info.py --json`, `cut_lengths.py --json`,
`split_by_key.py --json`) when you need data, not prose. Never read a
PCF file line-by-line to answer a question a script already answers --
the survey/info/check tools cover units, spools, split schemes, welds,
and open ends in milliseconds per file, and on jobs with hundreds of
spools that difference is hours. (Benchmark: deciding the scheme,
splitting an 805-component master into 89 spool sheets, and rendering
all 89 drawings with CSVs is one `--apply` run, ~2 s.)

## Library API

`src/pcf/` is importable directly for anything the scripts don't cover:

```python
import sys; sys.path.insert(0, "<skill>/src")
from pcf import load, save, derive_welds, build_cutlist, split_document, \
    merge_documents, render_pdf, RenderOptions, infer_dimensions
```

The parser is lossless: `write_document(parse_document(text)) == text`
byte-for-byte (verified against 752 production exports). Edits through
`Component.set()` preserve every other line verbatim.
