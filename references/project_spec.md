# Project workspace specification

## Layout

```
<project>/
    project.json    persistent render settings (see below)
    wiki.md         running change log -- newest entry first
    source/         unaltered copies of the original PCFs; READ-ONLY
    working/        editable copies, split sheets (_SHT_N / _SPL_<value>),
                    merge results
    drawings/       <stem>.pdf + <stem>_welds.csv + <stem>_bom.csv +
                    <stem>_cuts.csv + <stem>.dims.json
    */archive/      superseded files (moved, never deleted)
```

Tools find the project by walking up from any PCF path to the nearest
`project.json` (like git finds `.git`). Outside a project, artifacts land
beside the PCF and defaults apply -- a project is recommended, not required.

## The src folder (CAD-managed exports)

Customer PCFs usually live in a structured CAD/Autodesk resource folder
whose layout must not be disturbed. The workspace therefore never works in
that folder: `project.json`'s `src_dir` points at it, `check_source.py`
audits it (file list + byte content) against `source/`, and `--pull` copies
new/changed files into `source/` unaltered. The src folder is only ever
read.

Two placements for the workspace itself:

- **`pcf2isometric` subfolder** (default when `init_project.py` is given
  only `--src-dir`): the workspace is created at
  `<src-dir>/pcf2isometric/`, so outputs travel with the CAD job while the
  CAD files around them stay untouched.
- **User-selected folder anywhere else**: pass an explicit root plus
  `--src-dir`. Because the workspace is then not discoverable from the PCF
  paths, the agent must record the src-folder -> workspace mapping in its
  persistent memory so the next session finds it again.

## project.json

```json
{
  "north_axis": "Y",
  "quadrant": "NE",
  "paper": "tabloid",
  "logo_path": "C:/shop/logo.png",
  "company_lines": ["ACME MECHANICAL", "EL PASO TX"],
  "project": "UNIT 4 BOILER",
  "job": "4711",
  "requirements": ["ASME B31.1", "VT ALL WELDS"],
  "detect_ffw": false,
  "balloon_spread": 1.0,
  "src_dir": "C:/jobs/4711/Plant3D/Isometrics",
  "split_distance": null,
  "split_key": null,
  "split_mode": null,
  "spool_key": null,
  "target_min_components": 10,
  "target_max_components": 20,
  "auto_split": false,
  "not_to_scale": true,
  "skew_deg": 10.0,
  "flange_bar_mm": 12.0
}
```

- `balloon_spread` -- remembered callout-spacing preference; adjust it
  semantically with `render_iso.py --spread-welds` / `--pack-welds` (saved
  back here automatically) rather than editing by hand.
- `src_dir` -- the CAD-managed export folder (absolute, or relative to the
  project root). Set by `init_project.py --src-dir` or
  `check_source.py --src ... --save-src`.
- `split_distance` -- sheet-separation distance in native units; `null`
  means the stock default (1 inch, or 25 mm for metric files). Persist with
  `split_by_distance.py --distance D --set-distance`.
- `split_key` -- the job's grouping attribute for key-based splitting
  (e.g. `SPOOL-IDENTIFIER`); when set it is the preferred split and the
  pre-render check runs `split_by_key.py` against it. Persist with
  `split_by_key.py --key K --set-key`.
- `split_mode` -- the job's chosen split option from `process_pcf.py`'s
  menu: `"none"`, `"key"`, `"distance"`, or `"hybrid"` (distance sheets
  with spool labels and declared field welds). `null` means not chosen
  yet -- the next `process_pcf.py` run presents the four options. A
  legacy config with only `split_key` set behaves as `"key"`. Persisted
  automatically when an applied choice succeeds -- including one made on
  the express lane (`--express --split MODE`, which skips the options
  pass entirely at the user's instruction and records itself as
  `decided_by: express` in wiki.md).
- `spool_key` -- hybrid mode's labelling attribute (usually
  `SPOOL-IDENTIFIER`): spools are labelled on each sheet and welds
  joining two spools are declared field welds on the drawing and in the
  welds CSV `notes` column.
- `target_min_components` / `target_max_components` -- the soft
  components-per-drawing target (default 10-20) used only to rank the
  split options; the user can override it per run with
  `process_pcf.py --target MIN-MAX` or persistently here.
- `auto_split` -- when true the agent applies a needed sheet split without
  asking first (`--auto-split on` on either split tool); an undecided job
  applies `process_pcf.py`'s recommended option automatically.
- `not_to_scale` -- schematic rendering (default true): visual pipe lengths
  are clamped into a readable range and the sheet is stamped NOT TO SCALE.
  Rendering only; cut lengths and dimension text always stay true. Set
  false (or `render_iso.py --to-scale`) for true-scale drawings.
- `skew_deg` -- degrees of visual skew given to piping that is flat to the
  ground but runs on a 45/135/225/315-degree bearing, which a strict
  isometric draws as a vertical line right on top of the risers (default
  10; 0 = strict isometric; `render_iso.py --skew-deg` per render). Applied
  only to sheets that contain such a run. Rendering only; risers stay
  vertical and every dimension stays true.
- `flange_bar_mm` -- page length (mm) of the bar drawn across a flange's
  gasket face; default 12, twice the standard dimension offset. Raise it if
  a shop wants flanged connections to shout louder on a busy sheet.

Set once with init_project.py (ask the user for north direction, logo, and
quality requirements the first time); every render then inherits it. CLI
flags override per invocation.

## Rules the tools enforce

1. **The src folder is sacred, and so is source/.** Nothing in the CAD
   folder is ever written; nothing under source/ is ever modified or
   deleted. Split sheets, merges, and edits are written to working/.
2. **Archive, don't delete.** Overwriting a working PCF first moves the old
   one to `working/archive/` with a numbered suffix.
3. **Always render on save.** split_pcf.py, split_by_key.py --apply,
   split_by_distance.py --apply,
   and merge_pcf.py render their outputs immediately (drawing + weld CSV +
   dims sidecar stay in sync). `--no-render` exists for bulk staging only;
   a PCF whose artifacts are stale is a defect, re-render it.
4. **Split sheets are derived files.** They carry the `_SHT_N` (geometric)
   or `_SPL_<value>` (key-based) suffix, live
   in working/, are excluded from the source audit on both sides
   (check_source.py reports one found in source/ or the src folder as a
   problem), and every CSV export or weld-map upload comes from the sheets,
   never from the master PCF.
5. **Zips are transport, never a deliverable.** Outputs live on disk as
   this folder tree. Only a sandboxed session with no filesystem access
   may zip the workspace root to deliver it, and the zip must be
   restored immediately with `unpack_workspace.py` (which merges by the
   archive-don't-delete rule) -- a workspace zip left in a CAD folder or
   workspace is a defect. This one is *checked*, in four places, because
   it is a rule agents break:

   | where | what happens |
   |---|---|
   | `init_project.py` | prints the deliverable path and "do not zip it" as the workspace is created |
   | `check_source.py` | sweeps the workspace tree and the CAD src folder; each archive is a PROBLEM, listed in `stray_archives`, and `in_sync` goes false |
   | `process_pcf.py`, `render_iso.py` | end every run with the `deliverable:` banner; any stray archive gets a loud defect block (and `stray_archives` in `--json`) |
   | `validate_pcf.py` | a stray archive is an **ERROR** -- the CI gate exits non-zero |
   | `hooks/no_zip_guard.py` | a PreToolUse hook that denies the archiving command itself, before it runs |

   The detectors match `.zip`, `.7z`, `.rar`, `.tar`, `.tgz`, `.tar.gz`,
   `.tar.bz2`, `.tar.xz` (`pcf.is_archive`, `pcf.find_stray_archives`).
   Deleting a stray archive and running `unpack_workspace.py` are always
   allowed -- they are the fix. Re-zipping is never the fix.
6. **Log to the wiki.** Splits, merges, renders, pulls, and policy changes
   append one-line entries to wiki.md automatically. When you (the agent)
   make a judgement call -- choosing a split point, resolving an item-code
   collision, overriding a dimension -- add your own entry saying why.

## Revisioning drawings

Re-exports appear in the src folder; `check_source.py` detects them
(file-list + content diff against source/) and `--pull` snapshots them in,
archiving the superseded copy. Because weld numbering is deterministic and
dimension ids hash the 3D anchor points, re-rendering a revised PCF keeps
stable weld numbers and preserves dimension overrides wherever geometry did
not move. Bump the REV field via `render_iso.py --revision B`, reconcile
weld identity with `reconcile_welds.py`, and log the change in wiki.md.
The audit never looks at `_SHT_N` / `_SPL_<value>` sheets -- after pulling
a revised master, re-run `process_pcf.py` (the persisted `split_mode`
applies without asking again) to regenerate its sheets.
