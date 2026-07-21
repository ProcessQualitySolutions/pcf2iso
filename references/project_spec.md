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
  "auto_split": false,
  "not_to_scale": true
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
- `auto_split` -- when true the agent applies a needed sheet split without
  asking first (`--auto-split on` on either split tool).
- `not_to_scale` -- schematic rendering (default true): visual pipe lengths
  are clamped into a readable range and the sheet is stamped NOT TO SCALE.
  Rendering only; cut lengths and dimension text always stay true. Set
  false (or `render_iso.py --to-scale`) for true-scale drawings.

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
5. **Log to the wiki.** Splits, merges, renders, pulls, and policy changes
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
a revised master, re-run the job's split tool (`split_by_key.py` when
`split_key` is set, else `split_by_distance.py`) and regenerate its sheets.
