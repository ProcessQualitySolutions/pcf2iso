# Dimensional callouts: inference + human override

Automatic dimensioning is geometry-driven and deterministic, but every
number a fitter works to deserves human review -- so the system is
**infer, persist, override, re-render**.

## What gets inferred

Fabricators dimension to the points they can actually lay out, which are
**fitting centres**. Landmarks are ranked, and the rank decides who wins
when two of them crowd each other:

| rank | landmark | where it comes from |
| --- | --- | --- |
| 0 | **ELL CENTER** | elbow/bend tangent-intersection corner (its CENTRE-POINT) |
| 0 | **BRANCH CL** | tee centre / olet centreline on the header |
| 1 | **FLG FACE** | gasket-side face of a flange (the `FL` end, or the end nothing is welded to -- see below) |
| 1 | **VALVE CL** | valve centreline |
| 1 | **CAP** | the closed end of a cap |
| 1 | **RED LG** / **RED SM** | the large and small weld ends of a reducer |
| 2 | **LINE END** | genuinely open ends and `END-POSITION-OPEN/CLOSED` records -- but only where the run really stops, see below |

**An `END-POSITION` record is believed, but only where material actually
stops.** The record says "the line ends here", which is not the same claim
as "nothing continues past here", and two common exports break the second
one. `_is_run_terminus()` rejects both:

- **Drafting marks.** The dominant exporter ships pipe flow arrows and slope
  arrows as zero-length `MISC-COMPONENT` records (SKEY `CHPL`), each with its
  own coincident `END-POSITION-OPEN`, dropped wherever the drafter wanted the
  arrow -- routinely mid-run. `is_annotation_symbol()` already keeps these
  off the BOM; a landmark within `tol * 4` of one is now refused as well. An
  arrow in the middle of a plain 20'-0" riser was cutting it into two
  dimensions, and a single sloped leg into three stacked offset boxes --
  each fragment of a broken chain is an off-axis dimension that earns an
  offset box of its own.
- **Material passing straight through.** More generally, a point sitting
  strictly inside some component's straight body -- clear of both ends -- has
  pipe running through it whatever the record says. This catches exports
  that do not name the arrow in a description. An elbow's end-to-end chord
  does not count as a body here, for the same reason it is not a leg.

The same judgement is applied to the connectivity walk's open ends: a
zero-length mark is joined to nothing, so the graph calls *both* of its ends
open and would hand back the landmark the record was refused for. Nothing
here weakens the case the blanket trust was added for -- a run dead-ending
in a modelled field weld has material on one side only, so it is still a
terminus and still gets its landmark.

Where this merges two dimensions into one, the surviving dimension has a
**new `id`** (the hash of its two anchor points changes). A hand-edited
`.dims.json` entry keyed to either of the old ids stops applying; re-render
and re-apply the edit against the merged dimension.

**Pipe ends, nipple ends, and the weld ends of ells and tees are not
landmarks.** They are artifacts of how the model was cut into components,
they sit a bore-radius away from the point that matters, and letting them
in buries the real dimensions in noise. They become landmarks only when
they are genuinely open -- a spool terminus with nothing welded to it.

**A component that carries a landmark of its own never also contributes an
open end.** The ell corner, branch centreline, gasket face, valve
centreline and cap end *are* the points a fitter lays out to; admitting the
component's other end alongside one of them would dimension the component
itself -- a flange's 3 1/2" body, a valve's face-to-face -- which is a
number from a catalogue, not from the shop.

**An elbow contributes its two arms as legs, never its chord.** A dimension
can only exist along a leg, and `_collect_legs()` seeds legs from component
bodies -- so a run built entirely out of fittings established none and went
out blank. Two 6" elbows welded back to back are an 18" offset with no pipe
in it at all, and neither the offset nor the drop beyond it was dimensioned.
`_leg_segments()` now gives an elbow one segment per arm, each weld end out
to the tangent-intersection corner. The end-to-end chord stays excluded: it
is the diagonal across the bend, not a line the drawing draws. On an
ordinary spool the arms are collinear with the pipe they continue and merge
into its leg, so nothing is added.

**Flanges bolt to each other; they never weld to each other.** When the end
codes do not settle which end is the gasket (plenty of exports stamp neither
end), `_welded_end_index()` looks at what is joined to each end -- and it
must ignore flange neighbours entirely. The dominant exporter ships
weld-neck flanges as COUPLING records, so on a bolted pair each half saw the
other as a run member and counted the *gasket* end as welded, putting its
face landmark and its face bar at the back of the flange. Which half came
out backwards depended on adjacency order, so one of a pair drew right and
one drew wrong. Neighbours are also ranked -- pipe and turning fittings
outrank bare couplings, which outrank valves (as often bolted as welded) --
so a flange claimed at both ends resolves the same way every time instead of
by adjacency order.

**The reducer is the one component that carries two landmarks.** It is
where the line changes size, which the shop has to lay out on *both* sides
of, and its two ends sit on two different legs -- on an eccentric reducer,
two parallel centrelines an inch or more apart. A single landmark would
leave whichever leg it did not land on with one fewer point to chain to,
which is how the small-bore leg past a reducer went out with no dimension
at all. The two are tagged with a shared owner and the chain walk refuses a
consecutive same-owner pair.

**...and the one component whose own body *is* dimensioned.** The
catalogue-length rule above is right for a flange or a valve: nobody
measures out a 3 1/2" flange body, they buy it. A reducer is different --
the size change is laid out, and a fabricator asked for the callout by
name. `_reducer_body_dimensions()` emits it directly rather than by
relaxing the same-owner rule, which would also start dimensioning flanges
and valves. Two things about it:

- It is **axial**: from the large face to the small face *projected onto
  the run*. On an eccentric reducer the faces sit on parallel centrelines,
  so the straight line between them is longer than the fitting is; the
  axial leg is the longer of the two the offset makes and the number a
  fitter measures. The run direction is taken from a leg through the large
  end that is not the reducer's own chord; a concentric reducer has no such
  leg and its chord is the axis anyway.
- It ignores the `min_span` readability floor, because a reducer body is
  short by nature and would fail it on any sheet of a decent size. The
  renderer still declines a callout it cannot fit, and warns.

On an eccentric reducer the chain walk could never have produced this even
without the owner rule: the two faces are on parallel centrelines, so no
single leg holds both and the pair is never adjacent in any chain.

Flanges are recognised by description as well as record type: real
exports routinely ship weld-neck flanges as `COUPLING` records whose only
evidence is `ITEM-DESCRIPTION`. The BOM, cut list, and weld derivation
still classify strictly by record type, so material accounting is never
moved by this display heuristic.

Legs are **collinear runs, not single pipes**. Every straight component
axis in the model is merged into a maximal straight line, the stretches of
that line carrying material are walked, and the landmarks on each stretch
are chained. A run chopped into pipe / nipple / pipe by intermediate welds
still dimensions ell centre to ell centre in one span. Two separate runs
that happen to share an axis -- a hairpin returning on itself -- stay
separate, so nothing is dimensioned across thin air.

A leg can start from any component whose two ends bound a straight length
of line -- pipe, flange, valve, reducer, cap, coupling, tee run, in-line
instrument -- not pipe alone. Fittings that turn or branch (ells, olets)
are excluded, since the straight line between their ends is never drawn.
On an ordinary spool this changes nothing, because a flange or valve welded
into a run is collinear with the pipe beside it and merges into its leg.
It matters when there is **no pipe at all**: two flanges bolted to an ell,
routine on short tie-ins, used to have no leg to chain the landmarks along
and printed with no dimensions whatever.

**Overall-extent fallback, per connected group.** Landmarks are chained
along a leg, which requires them to share a straight line -- and they do not
always. When the leg walk leaves a **connected group** with no dimension
running between two of its own landmarks, the two furthest apart in that
group are dimensioned instead; a non-axis-aligned pair renders as a dashed
offset box, so such a spool prints its overall length and its offset
together.

This runs group by group, not once for the sheet. A sheet carrying a
laid-out run plus a detached flange-and-reducer stub used to leave the stub
bare twice over -- the fallback fired only when the *whole sheet* had
produced nothing, and refused outright whenever more than one connected
group was present. Nothing is ever measured across the gap between two
disjoint spools, and a group is only dimensioned when the span is worth
printing. A ship-loose item -- one landmark or none -- still gets nothing,
because there is nothing on it to lay out.

**Dropped dimensions are reported.** A dimension whose every axis leg is
under 1/4" in the model or under 1.5 mm on the page cannot be drawn. It used
to vanish silently while still being written to the sidecar with a real
value, so the only evidence was noticing the gap by eye. It now raises a
`RenderResult.warnings` entry naming the landmark pair and the value.

Landmarks closer together than 1% of the model diagonal collapse into the
**better-ranked** one beside them, so an open stub next to an ell centre is
absorbed by it. Two landmarks of the *same* rank are both kept however
close they sit: back-to-back elbows a bore apart are a real 45-degree
offset and the fitter needs the number. Values print as feet-inches to the
nearest 1/16".

## Isometric skew

Dimensions are drawn *on the isometric plane*, never screen-perpendicular:
the extension (leader) bars and the offset of the dimension line always
follow a projected world axis, and the dimension line itself is parallel
to the measured run -- so arrows, bars, and text all lie flat on an iso
plane, the way a hand-drawn iso reads.

### The text is sheared onto that plane, not rotated to the line

Rotating the value to the dimension line's angle keeps its glyphs square to
their own baseline, and the result reads as a flat label pasted onto an
isometric picture. What a drafter does by hand -- and what AutoCAD's
isometric text styles do -- is *rotate and oblique*, which is exactly the
linear map that sends the two text-space axes onto the two axes of the
plane. `_iso_text_frame()` returns that pair: the baseline runs along the
dimension line, the glyph strokes rise along the **goalpost offset**, and
`_Canvas.iso_text()` applies the matrix through `FPDF.transform`.

Only two orientations lie on any plane -- `(along, up)` and its negation;
anything else mirrors the letters -- so the choice is made by readability:
the one whose baseline reads left to right, or bottom to top when the
dimension is drawn dead vertical, which is the same rule the trade applies
to a plain orthographic vertical dimension. The background is knocked out
white *in the same frame*, so the knockout is the shape of the text rather
than an upright box several times its size.

### Where the value goes: three standard placements

Short dimensions are not a corner case on a fabrication iso -- nipples, weld
gaps and reducer offsets all land there -- and forcing the value onto a line
that cannot even carry its own arrows is how they came out illegible.
`_plan_dim_geometry()` picks by the drawn length of the dimension line:

| style | when | what is drawn |
| --- | --- | --- |
| `inline` | the span carries the text with an arrow's worth of line each side | the value **breaks the dimension line** and sits in the gap; arrows point outwards at each end |
| `leader` | the arrows fit but the text does not | full-length line with both arrows; the value stands off it with a **leader back to the middle of the double arrow** |
| `outside` | under four arrowheads of span (`_MIN_ARROWS_INSIDE_MM`) | the two arrows go **outside the goalposts, opposing each other**, and the value is leadered off the base of one |

All three are industry-standard, all three keep the text on the iso plane,
and the placement is scored for collisions like everything else -- the
leader line included -- so a leadered value picks the side of the run that
is clearest.

Point pairs that are **not** axis-aligned are decomposed into an **offset
box** drawn with dashed lines:

- two axes differ -> a dashed **rectangle** on that plane, with the two
  axis-aligned legs dimensioned;
- all three axes differ -> a dashed **cuboid**, with the three legs of the
  offset dimensioned.

Whether an axis counts as "differing" is judged **on the page, not against
the model diagonal**: a leg must draw at least 1.5 mm on the sheet and be
more than 1/4" in the world. Measuring legs against the model diagonal (the
readability rule that governs whole dimensions) is what made offset boxes
unreliable -- a 3" roll in a 40-foot line is well under 1% of the diagonal,
so the box collapsed and the callout degenerated into a single skewed line
with no indication the run rolls at all. Page space is the honest test, and
it accounts for the not-to-scale warp, which stretches exactly those short
legs into plain view. The world floor keeps modelled 1/16" weld root gaps
from being mistaken for offsets at any scale.

Each leg is dimensioned on the side that causes the fewest collisions:
every candidate placement (each perpendicular world axis, both signs) is
scored against the geometry already drawn, other dimension lines, and
label boxes, and the cleanest one wins; for boxes the corner path with the
lowest total score is dimensioned. Selection is deterministic, so the same
file always renders the same sheet. A `"text"` override on a skew
dimension prints on the direct point-to-point line instead of decomposing,
since one override cannot label three legs.

## The sidecar: `<stem>.dims.json`

Rendering writes/refreshes a sidecar next to the PDF. Each dimension has a
**stable id** (hash of its two 3D anchor points), so user edits survive
re-rendering and even re-exports of the PCF with unchanged geometry:

```json
{
  "dimensions": [
    {"id": "cf8ced77e4", "kind": "auto",
     "from": [0.0, 66.06, 100.0], "to": [0.0, 66.06, 130.0],
     "landmark_from": "ELL CENTER", "landmark_to": "BRANCH CL",
     "value": "23 15/16\"", "text": null,
     "offset_mm": 6.0, "suppressed": false}
  ]
}
```

## Override rules (edit the sidecar, then re-render)

- `"suppressed": true` -- hide an auto dimension.
- `"text": "7'-0\" VERIFY IN FIELD"` -- override the printed value (the
  geometry is untouched; use for hold dims, field-verify notes).
- `"offset_mm": 12` -- move the dimension line further from the pipe.
  Magnitude only (0 = flush on the run): which *side* the line lands on is
  chosen automatically for the fewest collisions, so a sign is ignored.
- Append `{"kind": "manual", "from": [x,y,z], "to": [x,y,z], ...}` -- add a
  dimension between any two 3D points (native PCF coordinates; take them
  from pcf_info.py output, cut_lengths.py, or the source file).

When the user asks for "more dimensions" or "dimension X to Y", add manual
entries rather than re-deriving; when they ask to declutter, suppress.
A future HTML artifact editor can manipulate the same sidecar -- the file
format is the contract.
