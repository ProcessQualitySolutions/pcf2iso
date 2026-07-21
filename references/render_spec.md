# Isometric rendering specification

How `render_pdf()` turns a PCF into a single-line isometric drawing, and
how weld page positions are captured.

## Projection

True isometric, drawn in page millimetres (top-left origin, y down):

```
east  contributes (+cos30, +sin30)   # down-right at 30 degrees
north contributes (+cos30, -sin30)   # up-right at 30 degrees
up    contributes (0, -1)            # straight up
```

Two user choices orient the plan before projection:

- **north_axis** (`Y` default, `X`, `Y-decreasing`, `X-decreasing`) - which
  PCF axis is plant north. Ask the user; it comes from the 3D model's
  orientation and cannot be inferred from the file.
- **quadrant** (`NE` default, `NW`, `SW`, `SE`) - the viewing corner;
  rotates the plan in 90-degree steps. If a drawing reads badly (runs
  overlap), re-render with another quadrant.

The model is uniformly scaled and centred into the drawing region
(left ~76% x top ~84% of the sheet inside the border) with margin reserved
for callouts and dimensions.

## Not to scale (default)

Real spools mix 40-foot runs with 2-inch nipples; drawn true to scale the
nipples vanish. `RenderOptions.not_to_scale` (default true, project.json
`not_to_scale`, `render_iso.py --to-scale` to disable) applies a
**monotonic piecewise-linear warp to each world axis before projection**:
the gap between adjacent coordinate planes is clamped so its projected
length lands in `[nts_min_mm, nts_max_mm]` (defaults 8/70 mm). Monotonic
per-axis mapping preserves topology exactly -- everything that touched
still touches, parallel runs stay parallel and ordered, axis directions
are unchanged -- and sub-gap features (the modelled 1/16" weld root gaps)
are never stretched. A bold **NOT TO SCALE** stamp is drawn bottom-left of
the drawing area (its box is registered so callouts route around it).

**The warp is rendering only.** Cut lengths, BOM totals, and dimension
text are computed from the true 3D model and never change; weld CSV
`world_x/y/z` stay true while the page x/y follow the warped picture (so
the weld-map upload matches what is drawn). With `not_to_scale` false the
warp and both NOT TO SCALE texts are omitted.

## Symbols (dispatch by component class)

| class | symbol |
|---|---|
| PIPE | heavy single line |
| ELBOW / BEND | two legs meeting at the CENTRE-POINT corner |
| TEE / CROSS | run line + branch line from centre |
| TEE-SET-ON / OLET | branch line from header centreline + small circle at base |
| VALVE | bow-tie triangles; subtype decoration (ball = open circle, globe = filled dot, check = flow tick, butterfly = cross bar, plug = square, relief = PSV text) from description/SKEY |
| FLANGE | line + perpendicular bar at each face (blind = extra heavy bar; slip-on = longer bars) |
| REDUCER | trapezoid; eccentric keeps the FLAT-DIRECTION side flat |
| GASKET | thin tick (no callout) |
| CAP | half-circle closing the end |
| COUPLING/UNION | thick segment + cross bar (weld couplings are not drawn -- they surface as weld dots) |
| SUPPORT | small square |
| INSTRUMENT/FILTER/TRAP | rectangle outline on the axis |
| END-CONNECTION-* | small circle + `CONT. <line>` text |
| unknown types | fallback line/dot (never crash the sheet) |

## Welds

`derive_welds()` output is drawn as **filled dots only** -- no leader, no
numbered balloon. The numbered balloons live as a separate overlay layer in
the weld-tracking system, not on the sheet, so the drawing stays readable
and the weld layer is owned where welds are tracked.

**Position capture still happens in the same pass that draws the dot** --
never re-measured from the PDF. Each weld records its dot x/y in page mm
plus its 3D coordinates. `render_iso.py` writes them to `<stem>_welds.csv`;
`weld_positions_to_canvas.py` scales the **dot** positions to canvas pixels
(`scale = canvas_width / page_width_mm`, uniform, no flip) for weld-map
upload -- the tracking system places its own balloons from there.

## Annotation

- **Dimensions**: see `dimensioning.md`. Drawn with isometric skew --
  extension bars and dimension-line offsets follow projected world axes so
  every callout lies on an iso plane; non-axis-aligned point pairs become
  dashed offset rectangles/cuboids with each leg dimensioned on the
  least-colliding side. Arrowheads, text rotated along the dimension line,
  shop feet-inches (nearest 1/16").
- **Drawing notes**: `RenderOptions.notes` (project.json `notes`,
  `--note`) prints a numbered **NOTES:** block at the top-left of the
  drawing region; its box is registered so dimensions and callouts route
  around it.
- **Material callouts**: every non-pipe BOM row gets one tight **square**
  item-number box (very little padding around the number) with a leader to
  the first instance. Placement uses greedy collision avoidance (push
  outward from the drawing centre, flip sides, clamp to the region).
- **Pipe callouts**: each pipe piece is labelled **in place, with no
  leader**, adjacent to the run, using its cut-list name (e.g. `2A`) rather
  than an item number. Pipe labels are placed first so the leadered
  material boxes route around them.
- **Crowding control**: `balloon_spread` (RenderOptions / project.json)
  scales the material-callout avoidance geometry -- leader length, push
  step, and the collision padding. 1.0 default; 1.35 is one "spread out"
  step; 0.74 one "pack closer" step; clamped to [0.4, 3.0]. Weld dots and
  in-place pipe labels are fixed to geometry and never move with it.
- **Overflow warning**: if the BOM or CUT LIST panel runs out of room and a
  table is truncated, a loud red `<TABLE> CUT OFF - SPLIT THIS SHEET`
  banner is drawn across the top of the drawing region and reported in
  `RenderResult.warnings` (with `bom_truncated` / `cut_truncated` flags).
- **BOM panel** (right ~24%): PC / DESCRIPTION / NPS / QTY, pipe quantity
  as total feet-inches; then the CUT LIST (longest first, labels =
  item-code + letter); weld count summary at the bottom.
- **Title block** (bottom ~16%): logo or company lines | PROJECT, JOB,
  LINE, DRAWING NO., DATE, REV | DRAWING PROPERTIES (key/value pairs from
  `RenderOptions.properties` / project.json `properties` / `--property
  KEY=VALUE`, e.g. `LINE SPEC: CS150`) | REQUIREMENTS notes | a small
  NOT TO SCALE tag (only when `not_to_scale` is on).
- **North arrow** top-left, direction computed from the projection.

## Artifacts

Every render writes a full data dump next to the PDF so the project folder
is a self-contained database, not just drawings:

- `<stem>_welds.csv` -- one row per weld (number, label, joint, NPS, dot
  page x/y, page size, 3D xyz, pipeline, the weld record's
  UNIQUE-COMPONENT-IDENTIFIER in a `uci` column, neighbours, and a trailing
  `map_item_id` column). The render leaves `map_item_id` empty -- this tool
  owns no weld identity; `weld_number` is only a provisional file-order
  ordinal. The tracking system's stable id is stamped in later by
  `record_tracking_welds.py` and carried across revisions by
  `reconcile_welds.py`, keyed on the durable `world_x/y/z` (the only identity
  that survives a re-render). See SKILL.md, "Weld identity lives in the
  tracking system".
- `<stem>_bom.csv` -- the bill of materials, mirroring the on-sheet panel
  (item, description, NPS, class, qty, length text + inches, weight, and a
  `ucis` column: the ";"-joined UNIQUE-COMPONENT-IDENTIFIERs aggregated
  into the row).
- `<stem>_cuts.csv` -- the cut list, longest first, one row per fabricated
  pipe piece (label, item code, spool, NPS, cut length, both ends'
  connection / neighbour / weld gap, direction, source, and the piece's
  `uci`).

The UCI columns let downstream systems (weld tracking, ERP) mesh CSV rows
back to the exact CAD component. All three files are produced together by
`render_artifacts()` (in `_common.py`), so a PCF is never rendered without
its derived data staying in sync. **When a master PCF has been split into
`_SHT_N` sheets, the sheets' CSVs are the deliverables -- never export or
upload from the master file's artifacts.**

## Paper

**tabloid (11x17) is the default and the target sheet** -- it is the
standard iso size in the oil, gas, food, and pharma fabrication world this
tooling serves. a3, letter, and a4 exist as overrides only. Always
landscape. Weld CSV rows carry the page size so downstream scaling never
guesses.
