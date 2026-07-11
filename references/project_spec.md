# Project workspace specification

## Layout

```
<project>/
    project.json    persistent render settings (see below)
    wiki.md         running change log -- newest entry first
    source/         original PCFs; READ-ONLY by convention
    working/        editable copies, split parts, merge results
    drawings/       <stem>.pdf + <stem>_welds.csv + <stem>.dims.json
    */archive/      superseded files (moved, never deleted)
```

Tools find the project by walking up from any PCF path to the nearest
`project.json` (like git finds `.git`). Outside a project, artifacts land
beside the PCF and defaults apply -- a project is recommended, not required.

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
  "balloon_spread": 1.0
}
```

`balloon_spread` is the remembered weld-balloon spacing preference; adjust
it semantically with `render_iso.py --spread-welds` / `--pack-welds`
(saved back here automatically) rather than editing by hand.

Set once with init_project.py (ask the user for north direction, logo, and
quality requirements the first time); every render then inherits it. CLI
flags override per invocation.

## Rules the tools enforce

1. **Sources are sacred.** Nothing under source/ is ever modified or
   deleted. Split parts, merges, and edits are written to working/.
2. **Archive, don't delete.** Overwriting a working PCF first moves the old
   one to `working/archive/` with a numbered suffix.
3. **Always render on save.** split_pcf.py and merge_pcf.py render their
   outputs immediately (drawing + weld CSV + dims sidecar stay in sync).
   `--no-render` exists for bulk staging only; a PCF whose artifacts are
   stale is a defect, re-render it.
4. **Log to the wiki.** Splits, merges, and renders append one-line entries
   to wiki.md automatically. When you (the agent) make a judgement call --
   choosing a split point, resolving an item-code collision, overriding a
   dimension -- add your own entry saying why.

## Revisioning drawings

PCF re-exports replace files in source/ under a new name (keep the old
one). Because weld numbering is deterministic and dimension ids hash the
3D anchor points, re-rendering a revised PCF keeps stable weld numbers and
preserves dimension overrides wherever geometry did not move. Bump the REV
field via `render_iso.py --revision B` and log the change in wiki.md.
