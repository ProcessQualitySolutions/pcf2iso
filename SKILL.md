---
name: pcf2isometric
description: >-
  Parse, inspect, split, merge, and render Piping Component Files (PCF) --
  the pipe-fabrication spool format exported by Plant 3D, Revit tools, and
  Isogen-class systems. Use when the user works with .pcf files or pipe
  spools: computing deterministic cut lengths with weld gaps, auditing a
  CAD export folder for revised files, splitting a line into sheets by a
  grouping attribute (SPOOL-IDENTIFIER, line number), by separation
  distance, or hybrid (distance sheets with spool labels and declared
  field welds between spools), merging spools with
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

## The workflow is four steps -- only two involve inference

Every job has the same skeleton, and the division of labour is
deliberate:

0. **Find the files.** *(inference)* Work out which PCFs the user means
   -- a CAD export folder, a glob, files named in the request. This is
   the first of only two places where you interpret anything.
1. **Investigate with the Python tools.** *(mechanical)*
   `check_source.py`, `pcf_info.py`, `split_stats.py` /
   `process_pcf.py --json` -- one invocation per folder, read the
   summary. There is nothing to figure out here: the scripts already ask
   every question worth asking and answer it for the whole batch at
   once.
2. **Decide.** *(inference)* Choose the split option -- from
   project.json or persistent memory when the job has history, otherwise
   by presenting the four-option table and asking the user.
3. **Render with the Python tools.** *(mechanical)*
   `process_pcf.py --split <choice> --apply` (or `render_iso.py` for
   re-renders), then present the outputs.

Steps 1 and 3 are tool invocations and nothing more. If you catch
yourself reasoning about the *content* of a PCF during them -- reading a
file to "understand" it, grepping for attributes, comparing files by eye
-- you have left the workflow; stop and run the script that answers the
question. The "Standard workflow" section below is this same skeleton
with the per-step details filled in.

**Steps 1-2 are skippable.** A user who already knows the split they
want does not need the analysis pass computed or a menu presented to
them; they can go straight from files to drawings in one command. See
"The express lane" below for the gate on when that is allowed -- it is
narrow, and it is the user's call, never yours.

## PCF files are black boxes -- hard rules

A PCF is plain readable text, and that is precisely the trap. This skill
exists to process *many* files that are each *very large* -- a
production export runs to tens of thousands of lines, a job to hundreds
of files. Agents that "take a quick look" at one file end up grepping,
re-reading, and looping across the folder hunting for information they
never needed, until the session drowns (this is an observed failure
mode, not a hypothetical -- it has crashed sessions). So the rule is
absolute, and it is a policy about scale, not a limitation of the
format: **treat every .pcf as an opaque black box that can only be
evaluated through the Python tooling.** You never learn anything from
PCF content directly -- only from script output.

- **Never load PCF content into context** -- no full-file Read, no cat,
  no grep for attributes, no line-by-line walk, no "sampling" a couple
  of files to get a feel for the batch. Every question (units, spools,
  welds, open ends, grouping keys, split schemes) has a script that
  answers it in milliseconds per file, folder-wide, in one invocation.
- The **only** exception is a script failure -- a parse error or unknown
  dialect. Then read **at most the first 200 lines** of that one file
  (Read with a limit): the header, units, first components, and grouping
  attributes are all visible there, which is enough to diagnose. Go
  straight back to the scripts; do not open a second file to compare.
- The standard path is **one trigger pull**: `process_pcf.py` sizes up
  the split options, splits, renders, and writes every CSV in a single
  process. You read its summary, never the files.

## Never create an archive -- hard rule

The deliverable is the **workspace folder tree**, written in place. You
never run `Compress-Archive`, `zip`, `7z a`, `tar -c`,
`shutil.make_archive`, or `zipfile.ZipFile(..., "w")` on any part of a
job, for any reason, including a user who asks for one -- see "Zips are
transport, never a deliverable" below for what to say instead. This is
the second observed failure mode of this skill (the first is reading
PCFs), and it is enforced mechanically, not on trust:

- `process_pcf.py` and `render_iso.py` end every run by printing
  `deliverable: <path>` and "do not zip it". That path is what you hand
  the user.
- `check_source.py` sweeps the workspace **and** the CAD folder for
  archives at session start and reports each one as a PROBLEM
  (`stray_archives` in `--json`, and `in_sync` goes false).
- `validate_pcf.py` **exits non-zero** when a workspace contains one.
- `hooks/no_zip_guard.py` is a PreToolUse hook that refuses the shell
  command outright. If you see its denial, the answer is not a different
  archiving command -- it is to give the user the folder path.

Deleting a stray zip, and `unpack_workspace.py`, are always allowed:
those are the fix.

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
| `scripts/check_source.py` | the source audit: diff the CAD src folder against source/ (file list + content, fast); `--pull` snapshots new/changed files in; also sweeps both trees for stray archives |
| `scripts/pcf_info.py` | reconnaissance: units, pipelines, spools, component tally, weld counts, open ends |
| `scripts/split_stats.py` | **step 1, stats only**: the four-option table (drawings + avg components per drawing), per file AND job aggregate, for any number of files in one invocation; read-only -- writes nothing, renders nothing. Skipped entirely on the express lane |
| `scripts/process_pcf.py` | **the one-shot pipeline**: present the four split options with drawings/avg-component stats, then split, render, export all CSVs in one process; at most two invocations per job (options menu, then `--split <choice> --apply`), or **one** with `--express --split <mode>` when the user has explicitly said to skip the analysis |
| `scripts/cut_lengths.py` | deterministic cut list: point-distance lengths, weld gaps per end, branch positions |
| `scripts/split_by_key.py` | survey grouping attributes (spool id, line number) across whole folders in one fast pass, then split one sheet per value (`_SPL_<value>` sheets); the preferred split when a coherent key exists |
| `scripts/split_by_distance.py` | sheet check + split: groups further apart than the split distance become `_SHT_N` sheets; `--spool-key K` renders them hybrid (spool labels + declared field welds) |
| `scripts/split_pcf.py` | split at a weld (`--at weld:N`) or coordinate; parts auto-render as `_SHT_N` sheets |
| `scripts/merge_pcf.py` | merge files; item-code reconciliation; NOT ADJACENT warnings |
| `scripts/render_iso.py` | PCF -> isometric PDF + `_welds.csv` + `_bom.csv` + `_cuts.csv` + `.dims.json` (plus opt-in `--zipmap` for `<stem>.zipmap.json`); **this is the batch renderer** -- pass any number of files/dirs in ONE invocation and the shared flags apply to all of them |
| `scripts/reconcile_zipmap.py` | reconcile `<stem>.zipmap.json` against a qcdatabase.ai Zipmap upload response (rewrites `id` to authoritative auto-numbered `label`, records top-level `qcdb_sync`, and optionally writes `--emit-label-map`) |
| `scripts/validate_pcf.py` | structure/geometry lint **plus the workspace check** (a stray archive is an ERROR); non-zero exit on errors (CI gate); `--no-workspace-check` lints PCFs only |
| `scripts/weld_positions_to_canvas.py` | scale weld page positions to canvas pixels for weld-map upload |
| `scripts/unpack_workspace.py` | restore a workspace delivered as a transport zip into the real folder tree (skips identical files, archives changed ones, `--delete-zip`) |
| `hooks/no_zip_guard.py` | not a workflow script -- a PreToolUse hook that denies any shell command archiving a PCF workspace (see "Never create an archive") |

## Standard workflow

The four-step skeleton above, filled in: items 1-2 here are step 0 plus
the mechanical investigation of step 1; item 3 is the step-2 decision
and the step-3 render; the rest is iteration and downstream export --
all of it through the scripts.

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
3. **Pull the trigger with `process_pcf.py`.** The job is three steps --
   generate stats, decide, render -- and the tools map onto them
   directly. `process_pcf.py source/ --json` does step 1 automatically on
   its first run; `split_stats.py source/ --json` is the same stats as a
   standalone **read-only** pass (nothing written, nothing rendered) and
   adds a **per-file breakdown** -- use it when the user wants numbers
   before anything happens, or when a batch is mixed and files may need
   different options. Either way, ONE invocation covers a whole folder;
   never loop over files. Splitting by key and splitting by distance are
   different *granularities*, not rivals, so the stats size up **four
   split options** -- each with its predicted drawing count and average
   components per drawing -- and `process_pcf.py` stops with status
   `needs_decision`:
   1. `none` -- no split, one drawing per master file (the common PCF
      use pattern)
   2. `key` -- one sheet per value of a grouping attribute
      (SPOOL-IDENTIFIER, line number)
   3. `distance` -- geometric sheets at the separation distance
   4. `hybrid` -- the distance sheets, PLUS spool labels drawn on each
      sheet and every weld joining two spools declared a **field weld**
      ("F.W." on the sheet face, label FW and "Field Weld" in the welds
      CSV notes column) -- big readable drawings that keep spool
      traceability
   Present the table and the script's recommendation to the user
   (**always show drawings count and avg components/drawing for all four
   options**), ask which they want, then re-run with
   `--split <choice> [--key K] [--distance D] --apply`. The first time
   you show the menu in a session, also explain in a sentence that this
   is an analysis pass ahead of the render pass, and that a user who
   already knows their split can tell you to skip it -- see "The express
   lane" below for how, and for the gate on when it applies. The
   recommendation targets **10-20 components per drawing** -- a soft
   target the user can override with instructions (`--target 5-30`, or
   `target_min/max_components` in project.json); a spool key averaging
   2-3 components per sheet is exactly what option 4 exists to fix. Read
   the other statuses and act:
   - `needs_confirmation` -- the scheme is known (persisted or CLI) but a
     split is not yet authorized. Ask **"Would you like me to split this
     into N drawings?"**, then re-run with `--apply`. With project
     `auto_split` true it never stops here (and an undecided job applies
     the recommended option automatically).
   - `ok` -- everything is rendered; present the drawings.
   An applied choice is persisted as the job's `split_mode` (plus
   `split_key`/`spool_key`/`split_distance`), so later sessions are one
   invocation. When no grouping key exists and every file is one
   connected group, there is nothing to decide -- files just render. The
   survey scores keys by *cohesion* (each value one connected island of
   piping -- the signature of a true spool/line key) and never proposes
   low-cohesion or near-singleton repeats like ITEM-CODE; unlabelled
   welds and gap couplings ride with their nearest connected neighbour,
   by geometry, not inference. The fine-grained tools (`split_by_key.py`
   survey/check, `split_by_distance.py` with `--spool-key` for manual
   hybrid) remain for manual control.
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
   landmarks, and the landmarks are **fitting centers**: ell corners and
   tee/olet centerlines outrank everything, then flange faces, valve
   centerlines, cap ends, and both weld ends of a reducer. Pipe ends,
   nipple ends and the weld ends of ells and tees are deliberately not
   landmarks unless they are genuinely open, and no dimension ever measures
   a component's own catalogue length -- a flange's 3 1/2" body, a valve's
   face-to-face. The **reducer is the exception**: the size change is laid
   out, so every reducer gets a callout across its own body, measured
   **along the run** (on an eccentric one that is the axial leg, not the
   diagonal across the offset).
   "Genuinely open" is checked, not assumed: an `END-POSITION` record that
   sits on a flow/slope arrow, or anywhere inside a component's body, is not
   a terminus and does not earn a landmark. Exporters drop those zero-length
   arrows mid-run, and believing them cut plain risers into two dimensions
   and single sloped legs into three stacked offset boxes.
   A spool with no pipe in it (two flanges on an ell) is still dimensioned
   to its flange faces. Any **connected group** the leg walk cannot chain
   falls back to its own overall extent, so a detached stub on a busy sheet
   is dimensioned too, and nothing is ever measured across the gap between
   two disjoint spools. Ship-loose items -- one landmark or none -- get no
   dimensions, which is correct: there is nothing on them to lay out. A
   dimension too small to draw now reports itself in `RenderResult.warnings`
   instead of vanishing silently.
   Dimensions draw with isometric skew -- leader bars, dimension lines
   **and the value's own glyphs** follow the iso axes, so the whole callout
   sits on one iso plane, and point pairs off those axes become dashed
   offset rectangles/cuboids with each leg dimensioned on the least-crowded
   side. The value takes one of three standard placements depending on the
   room available: breaking the dimension line, leadered off a full-length
   line, or -- too short even for the arrows -- arrows outside the
   goalposts with the value leadered off one
   (`references/dimensioning.md`). When the user wants changes, edit
   `drawings/<stem>.dims.json` -- suppress, override text, move, or add
   manual entries -- and re-render. Never hand-edit the PDF; the sidecar
   is the record.
7. **Push welds to tracking.** `<stem>_welds.csv` has every weld's number,
   type (SW/FW/FFW), joint, NPS, page x/y, the weld record's
   UNIQUE-COMPONENT-IDENTIFIER (`uci` column -- also in the BOM and cuts
   CSVs) so tracking-system rows mesh back to the exact CAD component,
   plus `spool` and `notes` columns (populated in hybrid mode: the weld's
   spool, or both spools and "Field Weld" for inter-spool joints). This
   data has two downstream uses: creating **zipmaps** (if the zipmap
   skill is available) or uploading **weld maps to qcdatabase.ai** via
   its MCP tools -- see "Uploading weld maps to QCDatabase.AI" below
   for the exact pipeline. When the drawing was split, upload from the `_SHT_N`
   sheets' CSVs.

## The express lane -- skipping the analysis step

Speed is what users of this skill care about, and the analysis pass costs
a round trip: the stats run, you present a table, the user answers, the
render runs. When the user already knows the answer, that round trip buys
nothing. `--express` deletes it:

```bash
python scripts/process_pcf.py source/ --express --split hybrid --key SPOOL-IDENTIFIER
```

That is the whole job -- split, render, every CSV -- with no options
computed and no menu. It requires the mode on the command line, implies
`--apply`, and stamps `decided_by: express` into the JSON, the printed
summary and wiki.md, so the record shows the split was the user's
instruction and not this skill's recommendation. Without a mode on the
command line it refuses to run rather than quietly falling back to the
recommendation -- that fallback would be exactly the guess the flag
disclaims. Name the `--key` too when the user gave you one: `--split
key`/`--split hybrid` without it still has to survey for the best
grouping attribute, which is the one piece of analysis express cannot
skip on the user's behalf.

**The gate: the user must have told you to skip the analysis.** Naming
preferences is *not* enough. The presence of a `--key` value, a split
mode in the request, or a remembered preference from a past job all still
get the normal analysis pass -- a user can have a preference and still
want to see what it costs before 300 sheets are cut.

| the user says | what you run |
|---|---|
| "skip the analysis, just split by SPOOL-IDENTIFIER" | express |
| "don't bother with the stats, hybrid like last time" | express |
| "render these hybrid, I don't need to see the options" | express |
| "split these by SPOOL-IDENTIFIER" | normal pass -- a preference, not an instruction to skip |
| "use hybrid, it's what we always use" | normal pass -- confirm the numbers, it is one extra second |
| "these are the same as yesterday's job" | normal pass (or the persisted policy, below) |

When it is ambiguous, run the analysis. It costs about a second on a
typical job, and the failure mode it prevents -- splitting a job into
hundreds of unusable drawings on an unchecked assumption -- costs far
more than that.

**Tell the user this exists.** The first time you present the four-option
menu in a session, explain the shape of the process in a sentence or two
-- an analysis pass that sizes up the four splits, then a render pass
that does the work -- and say that when they already know which split
they want, they can tell you to skip straight to rendering. Then they can
choose. `process_pcf.py` and `split_stats.py` both print this reminder
under the menu (`express_hint` in the JSON) so it does not get forgotten.
Say plainly what is given up: nobody sees the drawing counts before the
sheets are written.

Two things express does *not* skip:

- **Workspace setup and the source snapshot.** `init_project.py` (once)
  and `check_source.py --pull` still run -- the pull is data movement and
  the revision audit, not analysis, and without it there is nothing in
  `source/` to render. `pcf_info.py` *is* analysis: skip it in express
  mode.
- **The black-box rule.** Express is fewer script runs, never a licence
  to look inside a PCF yourself.

**Express matters most on the first run of a job.** An applied choice is
persisted as `split_mode` in project.json, so every later session in that
workspace is already a single `process_pcf.py source/` invocation with no
menu. If the user wants that from the start without being asked at all,
`auto_split: true` in project.json applies the recommended option
automatically -- still analysing, but never stopping. Express is the
faster of the two: it does not even measure.

## Cut lengths are arithmetic, not inference

`cut_lengths.py` reports |EP1-EP2| adjusted only by explicit PCF overrides
(CUT-PIECE-LENGTH, CUT-PIECE-ALLOWANCE). In the dominant Revit dialect the
1/16" root gaps are modelled as short "gap couplings", so geometry already
nets them out -- the per-end gap is still printed so nothing is silent. For
classic zero-length-weld exports, pass `--extra-gap`. If a user disputes a
length, show them the two END-POINTs and the gap report; do not adjust
numbers to match expectations.

## Splitting and merging

Four split schemes (`process_pcf.py --split none|key|distance|hybrid`),
three split tools, two derived-sheet name forms:

- **By key** (`split_by_key.py`): the preferred split. One sheet per
  distinct value of a grouping attribute (`--key SPOOL-IDENTIFIER`, a
  line-number field, or the pseudo-key `PIPELINE-REFERENCE` for one sheet
  per pipeline block). Run it with no `--key` to *survey* candidates
  across a whole folder in one pass. Components missing the key (bare
  welds, gap couplings) ride with their nearest connected neighbour.
  Sheets are named `<stem>_SPL_<value>.pcf` so the spool id is right in
  the filename. Deterministic; scales to hundreds of spools in seconds --
  splitting AND rendering an 89-spool master takes ~2 s.
- **By distance** (`split_by_distance.py`): the geometric grouping --
  components within the split distance (default 1 inch / 25 mm by units)
  stay together, groups further apart become separate `_SHT_N` sheets.
  Many single-component sheets in its check output means the distance
  scheme is wrong for that export; survey for a key instead.
- **Hybrid** (`process_pcf.py --split hybrid`, or `split_by_distance.py
  --spool-key K`): the distance sheets, rendered with the spool key.
  Each spool region gets a dashed-box label on the drawing, and every
  weld whose two sides carry different spool values is declared a field
  weld: "F.W." tag at the weld dot, label FW, spool column "SP-1 / SP-2",
  and **"Field Weld" in the welds CSV `notes` column** (which also rides
  into the weld-map upload notes). Use it when a pure spool split would
  make confetti (2-3 components per drawing) but the spool identities
  and the field welds between spools still have to be on record.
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

`render_iso.py --hide-weld-summary` hides the printed weld tally (shown by default). Weld marks, the weld CSV, and the component BOM remain. Explicit weld records are not BOM material rows.

When the cut list does not fit, the drawing points to continuation pages in the same PDF. Long notes wrap in a clear corner or continue within that PDF; weld coordinates always refer to the first drawing page.

## Group identical cut pieces (optional)

Use `--group-cuts-by-length` with `render_iso.py` or `process_pcf.py`
(including `--express`) to show CUT, NPS, LENGTH and QTY. Identical
unbranched pieces from the same stock and pipeline, with matching end
preparations, share the first group's drawing cut label. Distinct stock,
unknown ends and branch-bearing pieces remain separate. The per-piece
cut CSV keeps original labels and adds a trailing `drawing_cut` column
to map them to the printed group. Grouping is off by default and the default
CSV schema is unchanged. If the PDF needs continuation pages, both commands
report its page count and why it continued; weld coordinates always refer to page 1.

## Optional drawing styles

The current style is the default. Both `render_iso.py` and `process_pcf.py`
accept these independent, per-run overrides:

- `--line-weight-scale 1.2`: multiply main drawing strokes (range 0.8–1.25).
- `--dimension-font-scale 0.9`: multiply dimension text only (range 0.8–1.25).
  The dimension planner uses the adjusted text size when placing labels.
- `--dimension-style leader`: use leadered values rather than inline text
  when arrows fit; short dimensions still use outside arrows. `auto`
  preserves the current span-based behavior.

These change the drawing, not model dimensions, weld coordinates, or material
quantities. Title/BOM typesetting, weld-dot sizes and fitting geometry stay
fixed. The flags are not saved to project settings.

Starting points:
- Fine pen: `--line-weight-scale 0.85 --dimension-font-scale 0.9`
- Field print: `--line-weight-scale 1.2 --dimension-font-scale 1.15 --dimension-style leader`

## Fabrication allowances, jacketed piping, and title-block revisions (v0.3.1)

`render_iso.py` (and `cut_lengths.py` for the cut-length flags) also supports:

- `--ffw-as-shop`: relabel `FIELD_FIT` (`WF`) welds as `SW` (shop welds) while
  leaving regular field welds as `FW`. Changes the weld label only -- does not
  disable `--ffw-allow`, which still checks the underlying field-fit flag.
- `--ffw-allow <IN>`: add `<IN>` inches (e.g. `6`) to a pipe's cut length for
  each end at a field-fit weld, tag that end `FFW` in the cut list (`ENDS`
  column and `_cuts.csv`), and add `NOTE: ALL FFW INCLUDE +<IN>" IN CUT LENGTH`
  to the drawing notes. Sheet 1 leg dimensions stay true model lengths.
- `--sw-pullback <IN>`: subtract `<IN>` inches (e.g. `0.125`) from a pipe's
  cut length for each socket-weld end (unless that end is already tagged `FFW`)
  and tag that end `SW` in the cut list.
- `--jacket <J.pcf>`: overlay a jacket piping PCF onto the core spool sheet.
  Reads ONLY pipeline 0 of `<J.pcf>` (ignoring any second `*-CORE-REF` copy of
  the core), draws the jacket under the core as a shaded band with tapered caps
  and filled olet wedges, appends `[JACKET]` BOM rows after core rows, and
  dimensions consecutive `OLET C-C` spacing along each jacket section.
- `--rev-desc <TEXT>`, `--date <YYYY-MM-DD>`, and repeatable
  `--rev-row "NO|DESC|BY|DATE"`: populate the title-block revision table
  (alongside `--project` / `--job`). `--date` formats as `MM/DD/YY`; passing
  `--rev-row` replaces the default single revision row.

## Synthetic training / benchmark simulation flags (`--sim-*`, DO NOT USE IN PRODUCTION)

> **Hard rule for agents: NEVER pass `--sim-*` flags on production shop or
> fabrication drawings.** They exist solely for users explicitly building
> synthetic ML training or benchmark datasets. They intentionally inject
> non-PCF visual degradations, distractors, or viewport perturbations on top of
> the drawing without altering the PCF-standard compliance of the core parser,
> weld engine, or default classic renderer.

All simulation flags live under the `--sim-*` namespace (legacy aliases such as
`--show-iso-grid`, `--hide-weld-symbols`, `--blank-bom`, `--add-*`, and
`--spool-*` remain accepted for backwards compatibility):

- `--sim-blank-bom`: render an empty/blank BOM table (web-redliner simulation).
- `--sim-flow-arrows`: add synthetic inline flow-direction arrows on straight
  pipe runs when the PCF has no native `FLOW-ARROW` or `FLOW` attribute.
- `--sim-continuations`: add synthetic dashed continuation stubs, phantom
  elbows, and break squiggles at open ends.
- `--sim-pipe-supports`: add synthetic non-weld pipe-support (`SS`/`GS`/`AS`/`HGR`)
  symbols along straight runs.
- `--sim-insulation`: add synthetic parallel dashed insulation envelopes.
- `--sim-clutter`, `--sim-distractors`, `--sim-redlines`: add synthetic CAD
  annotations, 2D details/stamps, or engineering RFI redlines.
- `--sim-iso-grid`: draw a faint isometric grid behind the piping to simulate
  grid-paper / hand-drawn sketches.
- `--sim-hide-weld-symbols`: omit drawn weld marks from the PDF while still
  recording every weld's exact coordinates in `_welds.csv` for ground truth.
- `--sim-spool-scale`, `--sim-spool-offset-x`, `--sim-spool-offset-y`: scale or
  shift the spool within the drawing viewport for scale/position augmentation.

## Not to scale by default

Drawings render schematic: each visual pipe/nipple span is clamped into a
readable range (8-70 mm on the page) and the sheet is stamped **NOT TO
SCALE** bottom-left. This is *rendering only* -- cut-piece lengths,
dimension callout values, BOM totals, and the weld CSV's world coordinates
are always computed from the true model and never change; only the picture
is stretched or compressed for readability. Both `render_iso.py` and
`process_pcf.py` (including `--express`) accept `--to-scale` or
`--not-to-scale` for one run. Use `"not_to_scale": false` in project.json
to make true-scale the job default. `--nts-min-mm` and `--nts-max-mm`
tune the schematic range for that run; they do not enable schematic mode
by themselves. These flags do not save changes to project.json. Review
render warnings in the text output or each rendered sheet's `warnings`
array in `--json` output.
If a user asks why a short nipple looks long (or a long run looks short),
this is the answer -- point them at the printed dimensions.

**Piping off the world axes is scaled, not clamped.** A per-axis warp bends
anything that is not parallel to an axis, because the three axes are clamped
independently -- 2D and rolling offsets came out deformed, with elbow legs
drawn up to 47 degrees off the pipe they weld to. Skewed centrelines are
scaled by one shared factor across all three axes instead, which preserves
direction exactly; where several of them share coordinate range they take a
single factor between them and can end up drawn at true proportion. If a user
says an offset cluster looks cramped, that is why (`references/render_spec.md`).

**Eccentric reducer offsets are exempt** from the stretch, and the exemption
is an *interval*, not a pair of adjacent coordinates. The stricter old rule
lapsed on any sheet where something else sat between a reducer's two ends,
which inflated the real 1" offset to two full `nts_min_mm` steps and tore the
reducer symbol clean off the small side of its own run
(`references/render_spec.md`).

## Flat 45-degree runs are skewed off vertical

A true isometric draws piping that is flat to the ground but bearing
45/135/225/315 degrees as a **dead vertical line** -- the same line a riser
or downcomer draws, so the two land on top of each other. Sheets containing
such a run get the drafter's visual trick: the diagonal run is tilted about
10 degrees off vertical while risers stay exactly vertical
(`RenderOptions.skew_deg` / project.json `skew_deg` / `--skew-deg`; 0
renders a strict isometric). The plan axes shift ~2 degrees off 30 as the
price, and sheets with no such run are untouched. Like the not-to-scale
warp this changes the picture only -- every dimension, cut length and BOM
total is still computed from the true model.

## Always render on save

There is no supported path that writes a PCF without regenerating its
artifacts (split/merge `--no-render` is for bulk staging only, and the
batch must end with a render). If fpdf2 is missing, the PCF is still
written, then the command fails loudly -- install fpdf2 and re-render
before presenting results.

## Zips are transport, never a deliverable

The deliverable is always the workspace folder tree -- project.json,
wiki.md, source/, working/, drawings/ -- written directly to disk. If you
can write files to the destination (Claude Code, a filesystem tool, any
real file access), write the tree in place; **never zip outputs**, and
never hand the user a zip "for convenience". The one legitimate zip is
forced transport: a sandboxed session whose only delivery channel is
single-file downloads may zip the workspace root to get it out. Even
then the zip is not the end state -- the first action on the receiving
side is `scripts/unpack_workspace.py <zip> [--dest DIR] --delete-zip`,
which safely restores the tree (strips a wrapping folder, skips
byte-identical files, archives anything it would overwrite instead of
clobbering it, logs the merge to wiki.md). A workspace zip sitting in a
CAD folder or a workspace is a defect: unpack it, delete the zip, and
work from the tree.

**The "forced transport" exception is narrower than it sounds.** It is
about the *session's* capability, not about convenience, tidiness, file
count, or a user who would rather have one file. If you can write to the
destination folder, there is no exception -- and in Claude Code you
always can.

| the user says | what you do |
|---|---|
| "zip it up for me" / "send me a zip" | don't. Give them the workspace path and say the drawings are already on disk there. If they insist after that, they have overridden the rule -- zip it, tell them to unpack with `unpack_workspace.py`, and log it in wiki.md |
| "can you package this up" / "bundle the outputs" | the workspace folder **is** the package -- name the path and what's in it |
| "make it easy to email" | point at `drawings/` -- individual PDFs are what gets emailed; a zip of the whole workspace is not |
| nothing -- you are about to zip so the job "looks delivered" | stop. A finished job is a folder that exists, printed by the tool as `deliverable: <path>` |

**Never zip to work around a mistake.** If outputs went to the wrong
folder, move them. If sheets are missing, re-render. Archiving a bad
result just hides it.

The rule is checked, not assumed: `check_source.py` reports stray
archives as PROBLEMs, `validate_pcf.py` exits non-zero on them,
`process_pcf.py --json` carries `stray_archives` and `deliverable`, and
`hooks/no_zip_guard.py` denies the shell command that would make one.

## Uploading weld maps to QCDatabase.AI

### Atomic Zipmap 1.1 path (preferred)

Pass `--zipmap` to `render_iso.py` to emit `<stem>.zipmap.json` beside
`<stem>.pdf` (requires PyMuPDF / `fitz`, imported lazily only when
`--zipmap` is set):

- `--zipmap-schema-id <UUID>` — target `MapItemSchema` UUID (default placeholder `"welds"`).
- `--zipmap-dpi <N>` — display PNG raster DPI (default `150`, keeps PNG+PDF well under the 32 MB edge cap).
- `--zipmap-field-map <FILE|dst=src,...>` — optional mapping for extra schema data fields (privileged keys like `status`/`label` are rejected).
- `--zipmap-no-pdf` — emit PNG-only Zipmap (omits `pdf` and `pdf_b64`).

Each weld is emitted as a point item (`x2 == x`, `y2 == y`) in top-left
pixel coordinates with a stable `bim_component_id` (PCF
`UNIQUE-COMPONENT-IDENTIFIER` if present, else deterministic
`PCF:<stem>:<spool_or_MAIN>:W<nn>`) and populated `extracted_data`
(`title_block`, `bill_of_materials`, `cut_list`).

When the target project uses auto-numbering (`auto_rename=True`), reconcile
the upload response back locally:

```bash
python scripts/reconcile_zipmap.py drawings/spool.zipmap.json upload_response.json \
    --in-place --emit-label-map labels.json
```

This matches by `(schema_id, bim_component_id)` first (falling back to
`(schema_id, source_id)`), updates each item's `id` to the authoritative
returned `label`, stores a top-level `qcdb_sync` provenance block without
polluting `map_items`, and optionally writes `{drawing_number: {source_or_bim_id: label}}`
for downstream tools.

### Legacy step-by-step MCP path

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
marks -- and `weld_positions_to_canvas.py` anchors map items to those marks.
A butt weld is a filled dot; a **socket** weld is a square bracket opening
towards the pipe/nipple/swage that goes into the socket. (Careful: the
`WELDS - SW: n` tally counts *shop* welds, `Weld.label`, not socket joints,
`Weld.joint` -- see `references/render_spec.md`.)
Weld marks are fixed to geometry, so if welds look too crowded **in
QCDatabase**, that is the tracking system's layer to lay out (it owns the
balloons now); re-rendering will not move them. You can still improve
legibility of the *drawing* itself with a different `--quadrant` or paper
size, then re-run step 3 and re-create the items.

## 11×17 portrait for dense tall headers

Try `render_iso.py ... --paper tabloid-portrait` for a tall vertical
header with tightly spaced branches. This keeps the same 11×17 stock and
font sizes, but gives the station labels more vertical room. The existing
`tabloid` default remains landscape. To set portrait for a whole job, use
`init_project.py ... --paper tabloid-portrait`; subsequent
`process_pcf.py` runs inherit the `paper` value from `project.json`.

Check the print at actual size, and make sure all callouts and tables
remain legible. A page orientation change intentionally recalculates
page X/Y in the weld-position CSV without moving the welds in model space.
Register the new PDF and its matching CSV together; do not reuse old
landscape overlay coordinates on portrait.

## Continuation callouts name the next DRAWING, not the next spool

Where the piping runs off a sheet, the callout reads `CONT ON <drawing>`
plus the hand-off point's plant coordinates (`N ... E ...` / `EL ...`), with
an arrow carrying the run past the joint. **The name is the next rendered
isometric** -- sometimes one spool, sometimes a multi-spool sheet. It is
never the spool or pipeline reference the PCF carries, because that names
the neighbouring *piping*, and a sheet is not a spool.

That means the name can only be resolved across the **whole set of drawings
being rendered together**, so:

- `process_pcf.py` and `split_by_key.py` do it for you: they collect every
  sheet before drawing any of them, then resolve once over the set. Nothing
  to pass.
- `render_iso.py` resolves across the files named in one invocation -- so
  render a job's sheets **together** (`render_iso.py job/working/*.pcf`),
  not one at a time. `--peer PATH` adds sheets to match against without
  re-rendering them; `--no-continuations` turns the pass off.
- A sheet rendered entirely alone resolves nothing, which is correct: it has
  not been told what its neighbours are. Re-render it with its set.

If a continuation cannot be resolved -- the piping runs on past everything
being rendered -- the callout falls back to the file's own line reference
and `RenderResult.warnings` says so. Tell the user when that happens: it
usually means a sheet of that job was not in the render set.

## Callout crowding -- semantic control

`balloon_spread` no longer touches welds. It controls the **leadered
component callouts** -- the square boxes carrying an item number (materials)
or a cut-list name (pipe pieces). Both kinds draw identically: offset from
the centreline with a leader to the part. The user asks in plain language;
you translate to flags:

| user says | you run |
|---|---|
| "the item callouts are too crowded / spread them out" | `render_iso.py <files> --spread-welds` |
| "way too crowded" | `--spread-welds --spread-welds` |
| "too spread out, pack them closer together" | `render_iso.py <files> --pack-welds` |
| "reset the spacing" | `--balloon-spread 1.0` |

Each step multiplies/divides the factor by 1.35, clamps to 0.4-3.0, and is
**saved to project.json** -- the preference sticks for every future render
in that job. It only changes where the callout boxes land; weld dots and
the CSV positions used for the weld-map upload are fixed to geometry and do
not change.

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

Pass many files to one invocation (`split_stats.py source/`,
`process_pcf.py source/ --apply`, `render_iso.py working/*.pcf`) instead
of looping. **Batch rendering with shared arguments is just
`render_iso.py <files...> <flags>`** -- one process renders them all with
the same options (persist job-wide settings like quadrant/logo/notes in
project.json so even the flags are unnecessary). Use `--json` outputs
(`split_stats.py --json`, `process_pcf.py --json`, `pcf_info.py --json`,
`cut_lengths.py --json`, `split_by_key.py --json`) when you need data,
not prose. Never read a
PCF file to answer a question a script already answers -- the files are
black boxes (see the hard rules above); the survey/info/check tools
cover units, spools, split schemes, welds, and open ends in
milliseconds per file, and on jobs with hundreds of spools that
difference is hours. (Benchmark: the four-option menu over a
3-file, ~2000-component job runs in under 2 s; applying the hybrid
option -- splitting into 160 sheets and rendering every drawing with its
CSVs -- is one `--apply` run, ~7 s.)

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
