# PCF format essentials

A Piping Component File (PCF) is plain ASCII, one record per line, and is
the de-facto exchange format for pipe spools (originally Alias/Intergraph
Isogen, now Hexagon; V13/V15 reference guides).

## Structure

| starts at column 1 | starts at column 5 (indented) |
|---|---|
| header keywords (`ISOGEN-FILES`, `UNITS-*`) | -- |
| `PIPELINE-REFERENCE <name>` | pipeline attributes (`PIPING-SPEC`, `REVISION`, ...) |
| component types (`PIPE`, `ELBOW`, `WELD`, ...) | component attributes (`END-POINT`, `SKEY`, ...) |
| `MATERIALS` (must be last) | `DESCRIPTION` under an `ITEM-CODE` |

Order: header, then one or more pipelines each with components, then
MATERIALS. Tabs are illegal; tools normalise them to 4 spaces. The library
parses **losslessly**: unknown records and attributes survive byte-for-byte.

## Coordinates and units

Every keypoint line is `KEY  X  Y  Z  [bore]  [flags...]`:

- `END-POINT` - where the component connects (has a bore = nominal size)
- `CENTRE-POINT` - elbow/bend corner (tangent intersection); also the
  attachment point of set-on fittings (olets) on their header pipe
- `BRANCH1-POINT` / `BRANCH2-POINT` - tee/cross branch ends (have bores)
- `CO-ORDS` - single-point items (supports, bolts, instrument dials)
- `PORT-POINTn` - multi-port components

Axes are plant **East, North, Elevation**. `UNITS-CO-ORDS` (INCH, MM,
MM-HUNDREDTHS) and `UNITS-BORE` (INCH, MM, INCH-SIXTEENTH) are declared
independently -- never assume they match. `ANGLE` is hundredths of a degree
(9000 = 90 deg). Trailing END-POINT flags include the connection type:
BW (butt weld), SW (socket weld), FL (flanged), SC (screwed), PL (plain),
CP (compression).

## SKEYs

The SKEY picks the Isogen symbol; its last two characters usually encode
the end connection (`FLWN` weld-neck flange, `FLSO` slip-on, `ELBW`
butt-weld elbow, `TESO` set-on tee, `VGFL` flanged gate valve). Useful
inferences: `WN` implies butt weld, `SO` implies fillet weld.

## How welds appear in real files (three dialects)

1. **Explicit `WELD` components** - classic Isogen; often zero-length
   (both END-POINTs identical).
2. **Gap couplings** - the dominant Revit-exporter dialect: a `COUPLING`
   with `SKEY COCP` whose `ITEM-DESCRIPTION` says `Shop Weld - .0625` /
   `Field Weld - ...` and whose END-POINTs are exactly the root gap apart
   (0.0625" = 1/16"). The gap is **modelled in the geometry**, so pipe
   END-POINT distances already are cut lengths.
3. **Set-on attachments** - a `TEE-SET-ON`/`OLET` is welded to its header
   at its CENTRE-POINT.

`derive_welds()` handles all three and numbers welds deterministically
(file order). Adjacent components in dialect 2 may be laterally offset by
up to the gap width -- connectivity tolerance allows for this.

## Cut length rules (deterministic, no inference)

1. `CUT-PIECE-LENGTH` on the component wins outright.
2. Otherwise length = |EP1 - EP2|.
3. `CUT-PIECE-ALLOWANCE EP1|EP2 <v>` added per end.
4. In dialect 2 the gaps are already netted out of the geometry; for
   dialect 1 (zero-length welds) pass an explicit `--extra-gap` to subtract
   per welded end. Gaps found at each end are always reported.

## Fabrication vs erection

`FABRICATION-ITEM` / `ERECTION-ITEM` (bare triggers) or
`CATEGORY FABRICATION|ERECTION|OFFSHORE`. Components without an
`ITEM-CODE` are excluded from the material take-off.

## Continuation records

`END-POSITION-OPEN/CLOSED` and `END-CONNECTION-PIPELINE` (with `CO-ORDS`
and a `PIPELINE-REFERENCE`) mark line ends and connections to other
pipelines -- they are location markers, not physical components.
