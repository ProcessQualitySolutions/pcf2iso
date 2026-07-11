# Dimensional callouts: inference + human override

Automatic dimensioning is geometry-driven and deterministic, but every
number a fitter works to deserves human review -- so the system is
**infer, persist, override, re-render**.

## What gets inferred

Fabricators dimension between *landmarks*:

- **ELL CENTER** - elbow/bend tangent-intersection corner (its CENTRE-POINT)
- **FLG FACE** - the gasket-side face of a flange (the end not welded to pipe)
- **BRANCH CL** - tee centre / olet centreline on the header
- **VALVE END / CAP / LINE END** - component ends and open line ends

Every straight pipe leg is scanned: landmarks on (or projected onto) that
leg's axis are ordered and each consecutive pair gets one dimension.
Dimensions shorter than 1% of the model diagonal are skipped as
unreadable. Values print as feet-inches to the nearest 1/16".

## Isometric skew

Dimensions are drawn *on the isometric plane*, never screen-perpendicular:
the extension (leader) bars and the offset of the dimension line always
follow a projected world axis, and the dimension line itself is parallel
to the measured run -- so arrows, bars, and text all lie flat on an iso
plane, the way a hand-drawn iso reads.

Point pairs that are **not** axis-aligned (differing in more than one of
X/Y/Z, ignoring components under 1% of the model diagonal) are decomposed
into an **offset box** drawn with dashed lines:

- two axes differ -> a dashed **rectangle** on that plane, with the two
  axis-aligned legs dimensioned;
- all three axes differ -> a dashed **cuboid**, with the three legs of the
  offset dimensioned.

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
