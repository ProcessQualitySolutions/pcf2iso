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

### Skew of flat 45-degree runs

Piping that is **flat to the ground but bearing 45/135/225/315 degrees**
splits evenly between the two plan axes, and because those axes project at
+30 and -30 degrees, the run comes out as a **dead vertical line** -- the
same line a riser or downcomer draws. Drafters break the tie by hand with a
visual trick: draw the diagonal run about 10 degrees off vertical. Risers
stay vertical, so the two can be told apart.

`RenderOptions.skew_deg` (default 10; project.json `skew_deg`,
`render_iso.py --skew-deg`, 0 = strict isometric) is that trick as a plan
shear applied after the north/quadrant orientation:

```
e, n += k * (e - n) / 2          k = tan(skew_deg) / sqrt(3)
```

It leaves `e - n` -- and so a plan point's page y -- alone while sliding
`e + n` (page x) in proportion to it. Elevation is not touched at all.
Consequences, all of them deliberate:

- risers and downcomers stay **exactly** vertical;
- the flat 45-degree run tilts by `skew_deg` off vertical;
- the plan axes shift ~2 degrees off 30 (a diagonal cannot be tilted while
  both axes it is made of stay put -- 2 degrees on the axes buys 10 on the
  diagonal, and that is the cheapest trade available).

Because of that last point the shear is applied **only to sheets that
actually contain such a run**: the drawn pipe centrelines (pipe bodies and
elbow legs -- an elbow's end-to-end chord is a plan diagonal on any 90 but
is never drawn) are checked through the projector as configured, warp
included, and a run that is flat in the model but within ~8.5 degrees of
vertical on the page triggers it. An orthogonal spool -- the common case --
still renders as a textbook isometric.

**Rendering only**, like the not-to-scale warp: dimension text, cut
lengths, BOM totals and the weld CSV's `world_x/y/z` all come from the true
model. The north arrow follows the same projection, so it stays honest.

## Not to scale (default)

Real spools mix 40-foot runs with 2-inch nipples; drawn true to scale the
nipples vanish. `RenderOptions.not_to_scale` (default true, project.json
`not_to_scale`, `render_iso.py --to-scale` to disable) applies a
**monotonic piecewise-linear warp to each world axis before projection**:
the gap between adjacent coordinate planes is clamped so its projected
length lands in `[nts_min_mm, nts_max_mm]` (defaults 8/70 mm). Monotonic
per-axis mapping preserves topology exactly -- everything that touched
still touches -- and sub-gap features (the modelled 1/16" weld root gaps)
are never stretched. A bold **NOT TO SCALE** stamp is drawn bottom-left of
the drawing area (its box is registered so callouts route around it).

**Runs off the world axes are scaled, never clamped.** A run parallel to a
world axis draws at the projected direction of that axis whatever the warp
does to lengths, so it is safe. A skewed run -- any 2D or rolling offset --
is not: its page direction is `(sx*dx, sy*dy, sz*dz)`, and the three local
slopes have nothing to do with each other. Clamping them independently
swings the run to an arbitrary angle, and swings an elbow leg and the pipe
welded to it -- collinear in the model, but in different cells of the
breakpoint grid -- to *different* arbitrary angles. Measured on sheets that
came back from review, up to **47 degrees apart**: the fitting visibly not
on the pipe, which is what "2D offsets look deformed" was.

`_skew_rigid_spans()` fixes it. Every skewed centreline is cut at the model
points sitting on it, and each piece claims its coordinate extent on all
three axes with a single shared slope; `_build_nts_warp()` applies that
slope instead of clamping gap by gap, and `rigid` wins over the eccentric
`keep` exemption where they overlap. Because one slope covers all three
axes, a piece maps as `p -> s*p + c`: **direction exactly preserved**, so
collinear stays collinear and parallel stays parallel. Two pieces whose
claims overlap on any axis cannot both have their way -- the axis remap is
a function -- so they are merged and take one slope, iterated to a fixed
point. Each group's slope is the smallest that lifts its shortest piece to
`nts_min_mm`, capped so its longest stays under `nts_max_mm`; when a
group's own span ratio exceeds `max/min` the bounds cross, the cap wins,
and the group prints at true proportion. That is the honest answer for
geometry a per-axis warp cannot compress without bending it, and it is why
a dense offset cluster can still draw small. An orthogonal sheet -- the
common case -- produces no claims and warps exactly as it did before this
existed.

**Eccentric reducer offsets are exempt.** Not every small gap is a span
worth stretching. An eccentric reducer's two weld ends sit on centrelines
half an inch to an inch apart across the run; clamped up to `nts_min_mm`
that became a page jog seven times the real offset, so the pipeline
dog-legged at every reducer and the fitting could not show a flat side.
`_eccentric_offset_pairs()` collects those coordinate pairs as **intervals**
and `_build_nts_warp()` leaves any gap falling wholly inside one at true
proportion. It used to demand that the pair's two values stay *adjacent* on
that axis, which read as conservative and was simply broken: the moment
anything else on the sheet sat at a coordinate between a reducer's two ends
-- the rest of the spool routinely does, since the reducer straddles the run
centreline -- the interval was subdivided, neither half matched the pair, and
the offset was inflated to two full `nts_min_mm` steps after all. That is
what tore the reducer symbol off the small side of its own run. An interval
is only ever the width of one fitting's eccentricity, so nothing a fabricator
needs to see can hide inside one.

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
| TEE-SET-ON / OLET | a **boss tangent to the header**: a rectangle whose long edges are parallel to the run (so an iso-skewed parallelogram), standing off the centreline towards the branch, with the branch line leaving its outer face. See below |
| VALVE | bow-tie triangles; subtype decoration (ball = open circle, globe = filled dot, check = flow tick, butterfly = cross bar, plug = square, relief = PSV text) from description/SKEY |
| FLANGE | line + one long bar just behind the **gasket face only**, drawn on an isometric plane, with the face knocked out white so a bolted pair shows its gasket gap -- see below |
| REDUCER | trapezoid spanning its own two weld ends, faces on an iso plane; eccentric draws one edge flat along the run. See below |
| GASKET | thin tick (no callout) |
| CAP | half-circle closing the end |
| COUPLING/UNION | thick segment + cross bar. A **weld coupling** draws neither: it surfaces as a weld symbol, and only a plain run line bridges its gap. That gap is judged in the **model** (<= 0.26", the same threshold `welds.py` uses to recognise one), never on the page -- the not-to-scale warp exists to stretch short spans, and measuring the projected span let a warped 1/16" shop-weld gap escape suppression and stamp a bar across its own weld dot |
| WELD (record) | no body stroke; the weld pass draws the symbol |
| flow / slope arrow | **not material**: no BOM row, no item number, no balloon. Exporters ship these as MISC-COMPONENT records with a single repeated point and zero weight, so they classify as INSTRUMENT and used to earn a row apiece while drawing nothing. `is_annotation_symbol()` matches the *resolved* description (component's own, else the MATERIALS table) against "flow arrow"/"slope arrow" -- unambiguous, where their SKEY (CHPL) is not. They are **not dimension landmarks** either: each one carries a coincident `END-POSITION-OPEN`, and believing it split plain runs into two and three dimensions (`references/dimensioning.md`). The arrow glyph itself is not yet drawn |
| SUPPORT | small square |
| INSTRUMENT/FILTER/TRAP | rectangle outline on the axis |
| END-CONNECTION-* | no symbol of its own -- these points are handled by the continuation pass, which names the next *drawing* rather than the next line |
| unknown types | fallback line/dot (never crash the sheet) |

### Olets

A branch boss is drawn **tangent to the pipeline**, not as a centreline:

- long edges parallel to the header **as drawn on the page**, which makes it
  a skewed parallelogram on an isometric. The direction is taken from the
  projections of the header run's two end points, because that straight page
  segment *is* the line on the sheet -- a direction sampled a short way along
  the world axis is not parallel to it once the not-to-scale warp has acted;
- standing off the header centreline by 0.9 mm before it begins, so the
  0.9 mm filled weld dot the weld pass stamps at the branch root sits at its
  base instead of swallowing it;
- the branch centreline starts at the boss's **outer face**, not at the
  header centreline -- and is drawn **only when something is actually piped
  to the outlet**.

**Bare outlets get the boss and nothing else.** An olet record always carries
a BRANCH1-POINT: it says where the outlet *faces*, not that anything is
connected to it. Drawing the centreline out to it unconditionally left long
bare stubs running off spare or capped olets into empty sheet, which a
fabricator reads as "pipe continues here". `_olet_branch_connected()` decides
this per document -- any connection point of another real component landing
within `model_tolerance` of the branch point counts as attached -- and the
branch point still orients the boss either way. Components on *other* sheets
do not count: if the branch is piped elsewhere, the stub is not this drawing's
to show.

A set-on olet record carries only a CENTRE-POINT and a branch point -- no end
points of its own -- and it lands mid-pipe, so the connectivity graph does
not join it to the header either. `_olet_header_points()` therefore finds the
run by geometry: the component whose axis passes within tolerance of the
olet's centre. When nothing is found the symbol falls back to the iso axis
most square to the branch, which is the header direction whenever the branch
is perpendicular to the run.

**Classification.** `classify()` matches `OLET` anywhere in the (hyphen- and
underscore-normalised) component type, not just as a prefix. Exporters ship
these under trade names -- `WELDOLET`, `SOCKOLET`, `THREDOLET`, `NIPOLET`,
`LATROLET`, `THREAD-O-LET` -- none of which *start* with "OLET", so they used
to fall through to `OTHER` and draw as a bare line. Note this is a `classify`
change, so it also moves such records in the BOM (`_bom_class`), in
dimension landmarks (an olet yields a rank-0 `BRANCH CL`) and in weld
derivation. `OUTLET` and `INLET` do not match.

### Reducers

**Both faces are centred on the reducer's own two projected weld ends**, each
at its own end's half-width (1.9 mm large, 0.9 mm small), joined corner to
corner. The body used to be built out along the neighbour's axis to
`big + axis * reach`, with the small end merely *projected* onto that axis --
so wherever the small end was genuinely off the axis the tip landed where the
pipeline was not, and the fitting drew as a thin wedge floating clear of the
small-bore run. On one real sheet the gap was 10 mm. The neighbour's axis says
which way the pipeline *points* and nothing about where this fitting *ends*.

The faces lie on an **isometric plane**, not on a screen perpendicular: a
concentric takes `_iso_cross_dir()` like a flange bar, and an eccentric takes
the projection of its own measured flat direction, so a reducer that is flat
on the bottom draws with its flat on the elevation plane and its taper on
top. A screen perpendicular lies on no iso plane and read as a flat mark
pasted onto the picture.

The axis is still the *run*, never the chord between the reducer's own two
weld ends: on an eccentric those ends are on different centrelines, so the
chord leans across the pipeline and faces squared to it lean with it -- which
is how these came out as rhomboids lying across the pipe. `_reducer_runs()`
finds the axis from a neighbour, returning two points on that neighbour's
centreline so the caller projects both (same reasoning as
`_olet_header_points()`). Straight-bodied neighbours give their own ends;
elbows and tees go through `_run_axis_at()`, which returns **the leg the
reducer is standing on** -- an elbow's weld end out to its corner, a tee's
run or its branch depending which port was welded. An elbow's end-to-end
chord is the diagonal across the bend and is never a run direction.

On an eccentric, one long edge is **flat along the run** and only the far side
slopes. The flat comes out parallel for free, because on a real fitting the
centreline offset *is* half the difference in diameters: the large half-width
is grown to `half_small + step`, where `step` is the offset's own
across-the-run size on the page (`_step_across()` solves
`chord = a*axis + b*across`; a dot product is wrong here because `axis` and
`across` are two projected world axes and are not perpendicular on the page).
Growing it is also what keeps the small end *inside* the body -- left at the
schematic 1.9 mm while the offset drew at true proportion, the small end fell
off the bottom and the two long edges crossed in a bowtie. Where the offset is
under a millimetre on the page the schematic minimum takes over instead and
the flat comes out within a few degrees of the run.

*Which side* the flat falls on is measured from the model:
the small end's centreline is offset across the run towards the flat by half
the difference in outside diameters, so `_reducer_flat_offset()` reads the
across-run component of the end-to-end vector. Size and centreline are the
whole drawing rule. FLAT-DIRECTION is only the fallback, for exports that
put both ends on one centreline and leave the eccentricity implied; it names
a world axis, so it cannot describe a rolled run, and the measured offset
can. The centreline offset itself is drawn at true proportion -- see
"Eccentric reducer offsets are exempt" under Not to scale.

### Iso-plane cross bars

Bars drawn across a run (flange faces, olet bosses) go on a **world axis**,
not the screen perpendicular, so they sit on an iso plane at 30 degrees the
way they are drawn by hand. `_iso_cross_dir()` picks the axis most nearly
perpendicular to the run, elevation first so a flange on a horizontal run
draws upright.

**The tie band (`_ISO_CROSS_TIE_BAND`, 1e-3) is load-bearing.** Whenever a
run lies along one iso axis -- the common case, not a corner case -- the
other two are *exactly* 30 degrees off perpendicular and score identically,
so the fixed preference order decides. At a float-sized 1e-6 epsilon the two
halves of a bolted flange pair, whose runs point at each other and differ
only by accumulated projection noise, scored 0.866010 against 0.866041 and
chose different axes: the two face bars came out 60 degrees apart and drew a
great X across the joint. Genuine distinctions here are 0.866 against 0.5 or
0, so a band of 1e-3 can never merge two axes that really differ.

### Flanges

A flange draws its body line plus **one** bar, and four things about that
bar matter:

- **It goes on the flanged end, not the welded end.** The gasket face is
  the end marked `FL`, or -- when an export stamps both ends `PL`, which
  many do -- the end nothing is welded to. The welded end is an ordinary
  butt weld and is already marked by its weld dot.
- **It is about twice as long as a standard dimension offset**
  (`RenderOptions.flange_bar_mm`, default `2 x 6 mm`; project.json
  `flange_bar_mm`). A flanged connection has to be unmistakable at a glance
  on a full sheet. Slip-on flanges draw slightly longer still; blind
  flanges draw a second bar behind the first.
- **It is skewed to the isometric plane, not screen-perpendicular.** The
  bar runs along a projected world axis -- whichever is most nearly
  perpendicular to the run, trying elevation first so a flange on any
  horizontal run reads as an upright bar and one on a riser reads at 30
  degrees. A screen-perpendicular bar looks pasted onto the picture.
- **It stands `_FLANGE_GASKET_GAP_MM` (0.55 mm) back from the face, and the
  face itself is knocked out white.** Two flanges bolted together are
  coincident in the model, so both bars landed on the same point and the
  joint drew as a *single* bar -- one flange, not two faces with a gasket
  between them. Setting each bar back opens a black | white | black gap
  about a millimetre wide, which is how a fabricator reads a gasketed joint.
  The knockout is drawn `record=False`, so it never enters the collision
  geometry label placement scores against, and it is narrower than the
  setback so it cannot eat the other half's bar. A flange whose drawn body is
  shorter than three times the gap keeps its full body instead: better a
  joint with no gasket gap than a flange with no body. A blind flange's
  second bar moves *inboard* of the first for the same reason.

Flanges are matched by description as well as record type: real exports
routinely ship weld-neck flanges as `COUPLING` records whose only evidence
is `ITEM-DESCRIPTION`. The cut list and weld derivation keep classifying
strictly by record type, but **the BOM follows the flange test**, because a
flange is material and is always accounted for:

- a flange-looking record is counted (and shown in the `class` column) as a
  `FLANGE`, whatever type it was exported as;
- the "weld couplings are welds, not material" rule that keeps `Shop Weld -
  .0625` out of the BOM tests `is_weld_coupling()`, which asks the flange
  question first. Matching the bare word "weld" also matched `Weld Neck
  Flange RF STD #150`, which is how flanges came to be drawn on sheets that
  did not list them.

## Welds

`derive_welds()` output is drawn as a **symbol chosen by joint type** -- no
leader, no numbered balloon. The numbered balloons live as a separate
overlay layer in the weld-tracking system, not on the sheet, so the drawing
stays readable and the weld layer is owned where welds are tracked.

| `joint` | symbol |
| --- | --- |
| `BW` (and anything unclassified) | filled dot, r 0.9 mm |
| `SW` | **square bracket** at the joint, opening towards the inserted member: a spine drawn square across the run on an iso plane (via `_iso_cross_dir`) plus two arms along the run. A socket weld is a pipe, nipple or swage pushed *into* a socket and filleted at the shoulder, and it must not read like a butt weld |

The bracket's direction comes from `Weld.insert_toward`, a point on the side
the pipe enters from, resolved in `welds.py` by looking for a neighbouring
`PIPE`. When neither side is pipe -- a fitting welded straight to a fitting
-- there is no inserted member to point at and the symbol falls back to a
dot.

> **Naming caution.** `Weld.label` uses `SW` for **shop weld** and `FW` for
> **field weld**; `Weld.joint` uses `SW` for **socket weld**. The `WELDS -
> SW: n` tally in the BOM panel is the *label*, so it counts shop welds. In
> piping practice SW almost always means socket weld, so this legend reads
> as the wrong thing to a fabricator.

**Position capture still happens in the same pass that draws the dot** --
never re-measured from the PDF. Each weld records its dot x/y in page mm
plus its 3D coordinates. `render_iso.py` writes them to `<stem>_welds.csv`;
`weld_positions_to_canvas.py` scales the **dot** positions to canvas pixels
(`scale = canvas_width / page_width_mm`, uniform, no flip) for weld-map
upload -- the tracking system places its own balloons from there.

## Continuations

**The callout names the next rendered drawing, never the next spool.** A PCF
knows only which *pipeline or spool* carries on past a joint, and a sheet is
not a spool -- a distance split routinely puts several spools on one drawing,
and a spool split can name a sheet after only one of them. So the name is a
fact about the **set of documents being rendered together**, and
`continuations.build_continuation_map([(drawing_name, doc), ...])` resolves it
by cross-matching every sheet's piping against every other's.

A point is a hand-off when **another sheet's piping lands on it**. That test,
rather than local open-endedness, is the definition, because a spool cut at a
shop weld ends in a coupling whose outboard end sits one 1/16" root gap --
less than `model_tolerance` -- from its own inboard end: the connectivity
graph reads the boundary as *connected*, so it never appears as an open end
at all. Coincident points at one joint (coupling end, weld, pipe beyond)
collapse to a single mark, and the survivor is the one closest to the
neighbouring sheet, so both drawings print the same coordinates for the same
joint.

Two things suppress a mark:

- an `END-POSITION-OPEN`/`-CLOSED` record on the point (matched at the
  connectivity tolerance, not a multiple of it -- a spool can carry another
  end half an inch away that genuinely continues), and
- a `CAP`/`BOLT`/`GASKET`/`SUPPORT` end, which is where the line stops.

**`END-CONNECTION-PIPELINE` records are a source of names, not of exits.**
Real exports declare them in pairs, and both halves survive splitting
(`_build_parts` copies every connection record into each part of its
pipeline). Taken as exits they put a "continues on..." callout in the middle
of an unbroken run whenever both pipelines landed on the same sheet. They are
used only to label a genuinely open end whose continuation resolved to no
drawing in the set -- the piping runs on past everything being rendered. That
is the **unresolved** case: the callout prints the file's line reference, and
`RenderResult.warnings` says so, because a line number must not be read as a
sheet number.

Wiring: `process_pcf.py` and `split_by_key.py` collect every sheet they are
about to render before drawing any of them, then resolve once over the whole
set. `render_iso.py` resolves across the files named in one invocation (which
is what a glob gives), plus `--peer PATH` for sheets to match against without
rendering them; `--no-continuations` turns the pass off. A sheet rendered
entirely on its own therefore resolves nothing -- correctly, since it has not
been told what its neighbours are.

## Annotation

- **Dimensions**: see `dimensioning.md`. Landmarks are **fitting centres**
  (ell corners, tee/olet centrelines) first; pipe, nipple and fitting weld
  ends are not landmarks unless genuinely open. Drawn with isometric skew --
  extension bars, dimension-line offsets **and the text itself** follow
  projected world axes, so every callout, glyphs included, lies on an iso
  plane; non-axis-aligned point pairs become dashed offset
  rectangles/cuboids with each leg dimensioned on the least-colliding side,
  with leg visibility judged in page mm so the box survives on a large
  spool. Shop feet-inches (nearest 1/16"), in one of three standard
  placements chosen by the room available (`inline` / `leader` / `outside`
  -- see `dimensioning.md`).
- **Drawing notes**: `RenderOptions.notes` (project.json `notes`,
  `--note`) prints a numbered **NOTES:** block at the top-left of the
  drawing region; its box is registered so dimensions and callouts route
  around it.
- **Component callouts -- one style for materials and cut pieces.** Both are
  the same kind of mark (*this is the part in front of you, here is its
  number in the table*), so both draw the same way: a tight **square** box
  (very little padding around the label), **offset from the centreline**,
  with a **leader to the component**. Materials carry their BOM item number,
  pipe pieces their cut-list name (e.g. `2A`).
  - Cut labels used to be written bare against the run with no leader. That
    saved a line and cost clarity: with no leader, which run a label belongs
    to is inferred from proximity alone, and proximity is not an answer on a
    busy sheet or wherever the not-to-scale warp brings two runs close.
  - Pipe labels are placed **first**, so where the sheet is tight they get
    the shorter leaders: a cut piece is bound to one specific run, while an
    item number identifies a fitting the box already sits beside.
  - Placement is `_Canvas.place_label` with `avoid_geometry` on and 1 mm of
    required clearance, so a box has to keep whitespace from the drawn
    centrelines rather than merely not intersect them.
  - **Every non-pipe component instance** gets its own box, so a BOM row of
    qty 6 balloons six times, all carrying the same PC number. This is
    deliberate: a fitter has to identify the fitting in front of them, and
    one balloon on one of six identical elbows leaves the other five
    unidentified. Set `RenderOptions.balloon_every_instance = False` for the
    older one-balloon-per-BOM-row behaviour -- a much quieter page, at the
    cost of leaving repeated fittings uncalled.
  - `GASKET` and `BOLT` are the exception: they appear as BOM rows but return
    no anchor from `_draw_component`, so they are never ballooned regardless
    of this setting.
- **Continuation callouts**: every point where the piping runs off the sheet
  gets the run carried `_CONT_STUB_MM` (5.5 mm) past the hand-off into an
  **arrowhead**, plus a bordered block, leadered to that arrow, carrying
  - `CONT ON <drawing>` -- **the next rendered drawing's name**, and
  - the hand-off point's plant coordinates, `N ... E ...` / `EL ...`, in
    shop feet-inches. Written with `north_axis` applied (the same
    orientation the north arrow shows) but not the view quadrant, which
    picks the corner the drawing is seen from and moves nothing in the
    plant. The coordinates are what let a fitter tie two sheets together in
    the field without hunting for the matching end.

  See `continuations.py` and "Continuations" below for how the drawing name
  is resolved. The sheet's own `DRAWING NO.` title-block field defaults to
  its file stem (`render_artifacts`), so the name a neighbour prints is the
  name on the sheet.
- **Label placement** (`_Canvas.place_label`, shared by spool boxes, F.W.
  tags and material callouts): candidates are swept around a **ring** of
  directions at increasing radius, ordered so the natural position --
  straight out from the drawing centre, shortest leader -- is tried first
  and wins whenever it is free. Labels that pass `avoid_geometry` (spool
  boxes) also score against the drawn segments, not just against earlier
  label boxes, which is what keeps a spool id off the run it names. If
  nothing is clean the least-bad candidate is used; a label is never parked
  on its own anchor.
  **`clearance` (page mm, before spread) widens the box for the geometry
  test only**, so a label has to keep real whitespace instead of merely not
  intersecting. Not intersecting is a low bar: a box grazing a centreline
  scores clean and is taken at the shortest leader, which is how spool ids
  came out legible but crowded onto the run. The penalty is **graded** --
  crossing a line costs twice what crowding it does -- so when nothing is
  clean the least-bad candidate is the roomiest, not just the closest. With
  no clearance asked for the two boxes coincide and this is the old flat
  count, so callers that do not opt in are unchanged.
- **Choosing what to point at** (`_Canvas.place_label_multi`): placement moves
  the *box*; it cannot move the leader's **foot**. A pipe's anchor was hard
  wired to the midpoint of its projected body, and a midpoint is exactly where
  a branch tends to be -- an olet welded into the middle of a run got the
  cut-piece leader every time, landing on the olet symbol and its weld dot
  with the balloon then squeezed between the olet's own number and the spool
  label. A pipe callout is now offered **three** feet along its run
  (`_PIPE_ANCHOR_FRACTIONS`, `0.5 / 0.3 / 0.7`, midpoint first) and each is
  scored by its best box placement plus `_crowding_cost()` -- what it costs
  for the foot to land within `_ANCHOR_CLEARANCE_MM` (3 mm) of another
  component's anchor or a weld dot, priced per neighbour and by how close, so
  one nearby fitting beats three. The midpoint wins on a tie, so a clear run
  keeps the placement it had: across 29 real sheets only 8 of 106 pipe feet
  moved, and the 4 that were landing on a fitting or a weld dot dropped to 0.
  **Fitting** callouts keep their single anchor -- a balloon that does not
  point at the part it numbers is worse than a crowded one. `Callout`'s
  `anchor_x_mm` / `anchor_y_mm` in the CSV follow the chosen foot.
- **Spool annotations** (hybrid mode, `RenderOptions.spool_key` /
  project.json `split_mode: "hybrid"` + `spool_key`, or `render_iso.py
  --spool-key`): each spool region gets a **dashed-outline box** with the
  spool value, leadered (dashed) to the member component nearest the
  region's centroid -- visually distinct from the square material
  callouts. The box is **filled white before the outline is stroked**, so
  anything already drawn behind it is knocked out rather than showing
  through the text, and it is placed with geometry avoidance on, a
  12 mm minimum leader and `_SPOOL_LABEL_CLEARANCE_MM` (2.2 mm) of
  required whitespace. Spool boxes are drawn before dimensions, so a
  dimension line may still cross one; dimensions score against the
  registered label boxes and route around them where they can. Every weld
  whose two sides carry different spool values gets a small **F.W.** tag,
  and is exported with label FW, `spool` = both values ("SP-1 / SP-2"), and
  `notes` = "Field Weld". Weld dots themselves never move.
- **F.W. tags are set parallel to the centreline**, standing
  `_FW_STANDOFF_MM` (3.6 mm) off it on the side away from the drawing
  centre, with no leader. The direction comes from `Weld.insert_toward`,
  the pipe-side neighbour the socket-weld symbol already uses; with no
  pipe-like neighbour the tag falls back to a free-placed horizontal one
  with a leader. Free-placed horizontally in every case, four letters came
  to rest lying across the run at whatever angle it happened to be, which
  is not readable. The background is knocked out white **rotated with the
  text** -- an upright knockout around 30-degree text is far taller than
  the glyphs and takes a bite out of the run line and the weld dot beside
  it. The label box is still reserved as the upright AABB, which is the
  conservative choice.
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
  NOT TO SCALE tag (only when `not_to_scale` is on). Field values are
  trimmed to the *measured* column width by `_fit_text()`, with an ellipsis.
  The old fixed 52-character cut was chosen against a smaller font and cut
  every real drawing number mid-word while leaving most of the column empty.
- **North arrow** top-left, direction computed from the projection.

### Reading size

One constant, `_SHEET_FONT` (8 pt), sets everything a fabricator reads off
the drawing at arm's length on a shop floor: the **fab/spool label**, the
**dimension values** (`_DIM_FONT`), and the **title-block field values**.
They were 8, 6.0 and 6.5 respectively, which made the dimensions and the
title bar read as small print beside the label. Title-block field *labels*
stay a step below their values at 6.5 pt (`_TITLE_LABEL_FONT`) -- that
hierarchy is what makes the block scannable.

Item-number balloons (`_CALLOUT_FONT`, 6 pt) are deliberately **not** tied to
it: the box is sized to its text, so growing the number grows every balloon on
the sheet and costs the placement pass the room it needs. The BOM and CUT LIST
panel (5.5 pt) is a table read up close, not at arm's length.

## Artifacts

Every render writes a full data dump next to the PDF so the project folder
is a self-contained database, not just drawings:

- `<stem>_welds.csv` -- one row per weld (number, label, joint, NPS, dot
  page x/y, page size, 3D xyz, pipeline, the weld record's
  UNIQUE-COMPONENT-IDENTIFIER in a `uci` column, neighbours, `spool` and
  `notes` columns -- populated in hybrid mode: the weld's spool value, or
  both spools plus "Field Weld" for inter-spool joints -- and a trailing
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
tooling serves. The default is landscape; use `--paper tabloid-portrait`
for tall risers. A3, letter, and A4 are landscape overrides. Weld CSV rows
carry the actual first-page dimensions and positions. Cut-list and note
continuations use the same page size and do not add or move weld marks.

### Connected faces and collision-aware annotation layout

An ordinary flange remains a T, with one long bar on the gasket side. The
renderer selects a common cross-axis for each connected, nearly collinear
flange, gasket and inline valve set. It uses the longest member as the stable
reference. Branching/angle valves choose an axis at each port instead. A valve
face is inset at an FL end or a resolved mating flange/gasket. This is a
drawing convention, not a physical gap added to the model.

Automatic, default-offset straight dimensions try 9, 14 and 6 mm lanes
on up to four projected directions. Adjacent collinear spans prefer to stay
on one track. A manual dimension or a non-default offset (including zero)
keeps its specified magnitude. Offset-box legs keep their existing offsets.
The dimension sidecar describes the requested offset, not the final lane.
Material and pipe callouts score the leader path as well as its box, keeping
clear of part geometry, existing labels, extension lines and weld marks when
space allows. Search is deterministic and bounded; on a crowded drawing
the least-cost position can still require review.

To inspect a horizontal and a vertical assembly on one sheet:

    python scripts/render_iso.py examples/flanged_valve.pcf --out-dir review

The example is a symbol/layout check, not a fabrication drawing; no weld
records are specified. In particular this patch does not infer missing welds.

### Schematic fitting readability

Not-to-scale is a deterministic rendering mode, not an instruction for the
agent to redraw anything. Pipelines keep their model dimensions, materials,
weld XYZ, and connection points. Only PDF geometry and the page XY
registered to it move. `--to-scale` bypasses both visual length fitting and
the schematic review stamp.

The warp includes the inline valve, flange, and gasket spans in the same
skew-preserving calculations as their connected piping. After normal
fitting, an inline valve body projected below the `nts_min_mm` target
triggers at most two fitting-first layouts. They tighten ordinary spans
and reserve more of the projection for the entire valve body, even when
a centre point or other station subdivides it. The renderer keeps a trial
only if it reduces the count or total deficit of undersized valves without
making a formerly legible valve undersized. Root gaps and the eccentric
reducer protection are retained.

A crowded sheet, a nearly end-on view, or long and short rolled spans
constrained to the same slope can still prevent a good fit. The page then
says **SMALL VALVES: REVIEW VIEW OR SPLIT SHEET**; the CLI warning identifies
the BOM items. Changing the view or splitting the sheet into fabrication
spools is preferable to detaching a valve or masking a weld. Multiport
and angle valves are not treated as straight two-port bodies by this
pass. A short body is a layout flag, not a check of every symbol or
fabrication suitability.

Reproduce the original synthetic long-run case in separate output folders:

    python scripts/render_iso.py examples/long-run-valve.pcf --out-dir review/nts
    python scripts/render_iso.py examples/long-run-valve.pcf --to-scale --out-dir review/scale

### Catalog-aware symbols and drafting conventions

- Specific valve families use the catalog SKEY before prose: VT gate, VG
  globe, VY butterfly, VR/AR relief/vent, VB ball, VC/CK check. Basic or
  unsupported keys can use unambiguous wording (including the MATERIALS
  description), otherwise keep a neutral bow tie. A ball check is not a
  ball valve. A relief/vent key alone does not assert a PSV.
- CV/CA/C3/C4 identify control valves; the corresponding SV, MV and HV
  families and their angle/multiway variants indicate square, motor and
  hand, respectively. These work as valve glyphs on INSTRUMENT records
  without reclassifying the BOM. Direction comes from a compatible explicit
  SPINDLE-DIRECTION when present; a check key is not a flow-direction arrow.
  The renderer does not interpret every spindle/gearbox option.
- TI/TA/TO/TR identify trap geometries. FI is an inline filter, not
  automatically a Y-strainer: FY or an explicit Y-strainer description gives
  the cleanout mark. FA/FO/FR/FX preserve their angular/offset/return
  endpoint paths when centers are available. The projected cleanout mark
  without orientation data does not establish installation orientation or
  a third pipe connection. General instruments keep their own neutral mark.
- FLBL selects the blind double face and retains the normal flange T stem
  when two endpoints exist. Mating faces continue to share the prior
  assembly plane.
- Explicit WELD records do not appear as purchased items or material
  balloons; positional/identification exports stay intact. WW (shop), WS
  (erection) and WF (field fit) and common listed variants set the existing
  location label separately from BW/SW/fillet joint geometry. Offshore
  evidence is preserved in notes rather than creating a new CSV enum.
  A socket bracket remains attached to the weld's page position and opens
  toward a uniquely identified inserted pipe; unresolved pipe side uses a
  neutral dot. An actual socket weld coupling or butt weld union stays a
  material item. Legacy gap couplings still require both a joint-only
  description and short modeled span.

These are deterministic schematic conventions, not a claim of matching
every Isogen plot or ISO/ISA certification. Customer legend overrides,
remaining custom controls, other trap/strainer internals, safety discs,
support hardware, and indented/associated weld dialects need reviewed
reference plots and targeted coverage. Family references:
[Hexagon valve catalog](https://docs.hexagonppm.com/r/en-US/Isogen-Symbol-Key-SKEY-Definitions-Reference/Version-2016-14.0-UPDATED/282144),
[Hexagon extended SKEY index](https://docs.hexagonppm.com/r/en-US/Intergraph-Smart-3D-Isogen-Isometric-Drawings/11/83679),
[AVEVA filter catalog including FY](https://help.aveva.com/AVEVA_Everything3D/2.1/ISORM/ISORM4.04.08.html),
[Hexagon weld properties](https://docs.hexagonppm.com/r/en-US/PCF-Reference-Guide/Version-15/274377).
