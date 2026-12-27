# PCF Standard Compliance Audit — `pcf2iso`

**Reference Specifications Audited Against:**
- Hexagon Smart Isogen *PCF Reference Guide Version 15* (June 2025, 445 pp.; `Open Standards/MDs/V15/`)
- Hexagon Intergraph *PCF Reference Guide Version 13* (`Open Standards/MDs/V13/`)
- Production CAD/Revit PCF corpus (`Example PCF Files/`)

**Codebase Audited:** `C:\github\ProcessQualitySolutions\pcf2iso\src\pcf\` (`parser.py`, `model.py`, `units.py`, `skeys.py`, `flow.py`, `welds.py`, `geometry.py`, `cutlist.py`, `dims.py`, `continuations.py`, `jacket.py`, `render.py`, `themes.py`, `splitmerge.py`).

---

## Executive Summary

`pcf2iso` is strongly aligned with the core PCF coordinate, unit, connectivity, SKEY, and fabrication-isometric semantics, and its lossless parser guarantees byte-identical round-tripping (`write_document(parse_document(text)) == text`).

During this audit:
1. **Native PCF Flow Direction** (`FLOW-ARROW` information items and component-level `FLOW 1|2|3` attributes) was investigated against V13/V15 and implemented cleanly in `src/pcf/flow.py`, `model.py`, `skeys.py`, and `render.py`.
2. **6 direct PCF standard violations** were identified and fixed immediately (low-risk, zero regressions across the test suite).
3. **6 remaining direct contradictions / subtle violations** are documented below with exact spec citations, file/line references, and recommended fixes.
4. **Notable spec gaps** (valid V13/V15 constructs currently preserved losslessly by the parser but ignored/simplified during rendering or accounting) are cataloged by subsystem.
5. **Above-and-beyond extensions** (including `--jacket` combined core+jacket overlay, opt-in sheet themes, and synthetic vision-training flags) are verified to be non-contradictory; jacketed piping's presence in the official PCF V13/V15 spec is explicitly documented.

---

## PCF Flow Direction Specification & Implementation

### What the PCF V13/V15 Standard Defines

The Hexagon PCF Reference Guide defines **two official mechanisms** for flow direction:

1. **Standalone Information Item `FLOW-ARROW`** (`V15/17-other-information-items.md` §Flow Arrow; `V13/08-component-types-and-skeys.md` lines 2064–2094):
   ```pcf
   FLOW-ARROW
       CO-ORDS 2293.8600 0.0000 0.0000 4.0000
       SKEY FLOW
       FLOW 1
   ```
   - `FLOW-ARROW` is an **information item**, NOT a physical piping component (must not appear in BOM, cut list, or weld counts).
   - Mandatory attributes: `CO-ORDS`, `SKEY FLOW`, `FLOW <1|2|3>`.
   - `FLOW` semantics:
     - `1` — Flow from first `END-POINT` to second `END-POINT` of the host component on which the flow arrow sits.
     - `2` — Reverse of `1` (`END-POINT[1]` → `END-POINT[0]`).
     - `3` — Bi-directional flow.

2. **Component-Level `FLOW` Attribute** (`V15/11-allowable-attributes.md` §Flow Direction; `V13/08-component-types-and-skeys.md` lines 1224–1235 & 4282–4286):
   - Valid values: `1` (end 1 → end 2), `2` (end 2 → end 1), `3` (bi-directional).
   - Explicitly listed as an allowable attribute on 17 V15 component sheets: `VALVE`, `VALVE-ANGLE`, `SAFETY-DISC`, `FILTER`, `FILTER-ANGLE`, `FILTER-OFFSET`, `FILTER-RETURN`, `TRAP-OFFSET`, `TRAP-RETURN`, `INSTRUMENT`, `INSTRUMENT-ANGLE`, `INSTRUMENT-OFFSET`, `INSTRUMENT-RETURN`, `MISC-COMPONENT`, `MISC-COMPONENT-OFFSET`, `MISC-COMPONENT-RETURN`, and `MULTI-PORT-COMPONENT`.
   - Note: `DIRECTION` (`V13/08-component-types-and-skeys.md` p. 205) is **not** flow direction — it is a compound orientation text note for skewed valve spindles and eccentric reducer flats (e.g., `DIRECTION SOUTH 45 WEST`).
   - Note: Real-world Revit/CADmep exports occasionally emit zero-length `MISC-COMPONENT` records with `SKEY CHPL` and `ITEM-DESCRIPTION 6 inch pipe flow arrow` (with identical endpoints and no `FLOW` attribute). Those carry no geometric direction evidence and are treated as non-material drafting marks (`is_annotation_symbol()`) unless an explicit `FLOW 1|2|3` attribute is present.

### Implementation in `pcf2iso`

- `src/pcf/model.py`: Added `FLOW-ARROW` (and all other V15 standalone information items) to `CONNECTION_RECORD_PREFIXES` so `real_components()` automatically excludes them from BOM, welds, cutlist, dimensions, and continuations. Added `Component.flow` property (`1 | 2 | 3 | None`).
- `src/pcf/skeys.py`: Added `FLOW-ARROW` → `"FLOW_ARROW"` in `classify()`.
- `src/pcf/flow.py`: Added `FlowArrow` dataclass and `derive_flow_arrows(doc)` resolving:
  - Standalone `FLOW-ARROW` records via `MASTER-COMPONENT-IDENTIFIER` or nearest collinear host segment (preferring `PIPE` in the same pipeline), skipping off-sheet orphans after splitting.
  - Component-level `FLOW 1|2|3` attributes on straight, angled (`CENTRE-POINT`), pipe, and zero-length annotation components.
- `src/pcf/render.py`:
  - Added `RenderResult.flow_arrows` and `_draw_native_flow_arrows(...)`: draws solid inline arrowheads on pipes (single arrowhead for `1`/`2`, opposing double arrowheads for `3`, interpolated along the projected host segment so NTS warp and skew stay exact) and parallel offset arrows beside valves/filters/safety discs/instruments (placed away from valve spindles/operators).
  - Kept `--add-flow-arrows` (`options.add_flow_arrows`) as the opt-in synthetic training generator, now gated by `if options.add_flow_arrows and not native_flow_arrows:` so synthetic arrows never conflict with native PCF flow arrows.

---

## 1. Direct Contradictions & Violations of the PCF Standard

### 1A. Violations Fixed in This Audit

| # | PCF Standard Rule & Citation | Previous `pcf2iso` Behavior | Fix Applied |
|---|---|---|---|
| **F1** | **Information items are not physical components** (`V15/17-other-information-items.md`: *"These items are not piping components"* — `FLOW-ARROW`, `INSULATION-SYMBOL`, `FLOOR-SYMBOL`, `WALL-SYMBOL`, `LOCATION-POINT`, `PIPE-BREAK`, `BIP-IDENTIFIER`, `INDUCTION-START/END`, `ISO-SPLIT-POINT`, `SPOOL-IDENTIFIER`, `SYSTEM-SPLIT`, `BYPASS-CLOSURE-POINT`; `V15/15-reference-dimensions.md`: `REFERENCE-DIMENSION*`, `REFERENCED-ITEM`; `V13/20-topic-jacket-core-pipelines.md`: `JACKET-COMPONENTS`). | `model.py:34-41` (`CONNECTION_RECORD_PREFIXES`) only listed `END-CONNECTION-`, `END-POSITION-`, `TAP-CONNECTION`, `NOZZLE`, `MESSAGE`, `TML`. All other V15 info items entered `real_components()`, generating bogus BOM rows (`item="?"`), stray dots on the sheet, and bogus `LINE END` dimension splits. | Added all V15 standalone information items (including `FLOW-ARROW`) and `JACKET-COMPONENTS` to `CONNECTION_RECORD_PREFIXES` in `model.py` and guarded `_build_bom` against `FLOW_ARROW`. |
| **F2** | **V15 `MATERIAL-IDENTIFIER` linking in `MATERIALS`** (`V15/09-materials.md`, `V15/18-material-attributes.md`): Best practice is `MATERIAL-IDENTIFIER n` at col 1 with indented `ITEM-CODE` and `DESCRIPTION` at col 5; components link via `MATERIAL-IDENTIFIER n`. | `model.py:348-364` (`materials_descriptions()`) reset `current = value` on `ITEM-CODE`, overwriting `MATERIAL-IDENTIFIER` so `out[mat_id]` stayed `""`. `render.py:_build_bom` and `_draw_callouts` only checked `comp.item_code`, emitting `?` and raw component type for all V15 `MATERIAL-IDENTIFIER` components. | Updated `PcfDocument.materials_descriptions()` to associate `DESCRIPTION` with both `MATERIAL-IDENTIFIER` and its indented `ITEM-CODE`; added `PcfDocument.materials_item_codes()`; wired `_build_bom`, `_draw_callouts`, and symbol description lookup in `render.py`. |
| **F3** | **BOM suppression attributes** (`V15/11-allowable-attributes.md` §Material List Control; `V13/08-component-types-and-skeys.md` pp. 195–197): `MATERIAL-LIST EXCLUDE`, `NOT-ON-MATERIAL-LIST`, and `BOLT-NOT-ON-MATERIAL-LIST` exclude a component from the BOM. | `render.py:_build_bom` never checked these attributes; excluded components (e.g., core components in a jacket PCF or existing reference pipe) appeared on the BOM. | Added `_is_excluded_from_bom(comp)` in `render.py` and checked it in `_build_bom()`. |
| **F4** | **External keypoint connection type codes** (`V15/10-coordinates.md` §Connection Type Codes & `V15/93-special-types-of-joint.md`): `PF` (Push Fit) is one of the 5 core connection codes; `CL`, `GL`, `FA` are standard joint codes. | `model.py:28` (`CONNECTION_TYPES`) omitted `PF`, `CL`, `GL`, and `FA`, causing `Point.connection_type` to return `None` for valid push-fit/clamped/glued/flared endpoints. | Added `"PF"`, `"CL"`, `"GL"`, `"FA"` to `CONNECTION_TYPES` in `model.py`. |
| **F5** | **Do not imply a weld where an explicit `WELD` is supplied** (`V13/20-topic-welds.md` p. 156: *"If Isogen identifies that a weld has been supplied in the PCF at the expected location, it does not imply a weld at that point"*; `V13/20-topic-olets.md` pp. 115–117 shows explicit associated `WELD` at `OLET` `CENTRE-POINT` with `LOCATION CP`). | `welds.py:290-297` unconditionally synthesized a `source="set-on"` weld at every `OLET`/`TEE-SET-ON` `CENTRE-POINT`, creating duplicate welds when an explicit `WELD` was already present at that coordinate. | Pre-collected explicit `WELD` positions in `derive_welds()` and skipped the synthesized `set-on` weld when an explicit `WELD` already sits within tolerance of `CENTRE-POINT`. |
| **F6** | **Complete V15 weld SKEY set & `ERECTION-ITEM`/`OFFSHORE-ITEM` triggers** (`V15/86-component-weld.md`, `V13/20-topic-welds.md` pp. 164–168, `V13/08` pp. 195–197): Mitre welds (`WM`/`WMD`/`WMT`, `WMS`/`WMSD`, `WMF`/`WMFT`, `WMO`/`WMOD`), `WWA`, `WSSR`, `WVST`, `WOFD`, `WOSR`, jacket welds `WWJ`, and bare `ERECTION-ITEM`/`OFFSHORE-ITEM` triggers define weld categories. | `welds.py:78-110` omitted all mitre weld SKEYs and `WWA`/`WSSR`/`WVST`/`WOFD`/`WOSR`/`WWJ` and ignored bare `ERECTION-ITEM`/`OFFSHORE-ITEM` triggers, mislabeling `WMF`/`WMS` as shop welds (`SW`). | Expanded `_FIELD_FIT_KEYS`, `_FIELD_KEYS`, `_SHOP_KEYS`, `_OFFSHORE_KEYS` to full V15 coverage and checked `comp.has("ERECTION-ITEM")` and `comp.has("OFFSHORE-ITEM")` (deliberately not letting bare `FABRICATION-ITEM` override Revit `"Field Weld"` gap-coupling descriptions). |

---

### 1B. Remaining Open Contradictions / Violations (Documented with Recommended Fixes)

| # | PCF Standard Rule & Citation | `pcf2iso` Location & Current Behavior | Impact & Recommended Fix |
|---|---|---|---|
| **V1** | **Pulled `BEND` (`SKEY PB`) is pipe, not a separate fitting or welded joint** (`V15/20-extraction-techniques.md` §Pulled Bends: *"No welds are shown for the bend... Bend does not appear separately in the material take-off (MTO). Bend length is added to the length of pipe."*). | `skeys.py:52` classifies all `BEND*` as `"ELBOW"`. Consequently: (a) `_build_bom` (`render.py`) lists pulled bends as separate `ELBOW` fittings; (b) `cutlist.py` does not add bend arc length (`BEND-RADIUS` × `ANGLE`) to adjacent pipe cut lengths; (c) `welds.py:41` (`detect_ffw=True`) treats `ELBOW` as weldable and implies FFWs at pulled bend ends. | **Medium** (affects files with pulled bends). **Fix:** Detect pulled bends (`comp.type.upper() == "BEND"` with `SKEY` in `{"PB", "PB+D"}` or `BEND-RADIUS` set without fitting end-suffix), exclude them from separate fitting BOM rows & `detect_ffw`, and accumulate their arc length into pipe length/cutlist. |
| **V2** | **`SO` suffix means Set-On (welded) on tees, not Flanged** (`V13/20-topic-tees-fabricated.md` pp. 140–143: `TESO`, `TSSO`, `TTSO`, `TOSO`, `TYSO` are welded set-on/stub-in tees; `V15/44-component-flange.md`: `FLSO`/`FOSO` are slip-on flanges). | `skeys.py:42-43` (`connection_from_skey()`) unconditionally returns `"FL"` for any SKEY ending in `"SO"`, so `connection_from_skey("TESO") == "FL"`. (Currently unused internally, but exported in public API.) | **Low** (public helper only). **Fix:** Return `"FL"` only when prefix is flange (`FL`, `FO`, `JF`); return `"BW"` or `"FW"` (or `None`) for tee prefixes (`TE`, `TS`, `TT`, `TO`, `TY`). |
| **V3** | **Components without `ITEM-CODE` (or `MATERIAL-IDENTIFIER`) are excluded from MTO by default** (`V15/09-materials.md`: *"When IDFGEN encounters a component that has no item code specified, by default the component is excluded from the material list"*; `V13/08` p. 195; also stated in `pcf2iso/references/pcf_format.md:73`). | `render.py:3592-3605` (`_build_bom`) includes components with no `ITEM-CODE` and no `MATERIAL-IDENTIFIER`, assigning `item = "?"`. | **Low** (deliberately kept for now so minimal test fixtures without `ITEM-CODE` continue passing). **Fix:** Add an explicit `strict_mto: bool = False` option (or update fixtures and default to excluding uncoded items per V15). |
| **V4** | **`CAP` closed end vs. welded end is not fixed to `END-POINT[0]`** (`V15/24-component-cap.md` specifies two `END-POINT`s; order depends on pipeline flow direction). | `render.py:2270-2274` hardcodes `end = eps[0]` and draws the cap dome at `eps[0]`. By contrast, `dims.py:354-366` (`_cap_end`) uses connectivity (`_welded_end_index`) to find the closed end. If `END-POINT[0]` is the welded end, the dome renders backward at the weld joint. | **Medium** (visual bug whenever flow enters a cap from EP0→EP1). **Fix:** Reuse `_cap_end` / connectivity to pick the unwelded end in `_draw_component`. |
| **V5** | **`SAFETY-DISC` (`SKEY RD`) is a flow-bearing inline component, not a silent gasket** (`V15/53-component-safety-disc.md`: mandatory 2 `END-POINT`s, optional `CENTRE-POINT`, `SKEY RD`, supports `FLOW` and BOM/tag callouts). | `skeys.py:67` classifies `SAFETY-DISC` as `"GASKET"`. `render.py:2258-2264` draws gaskets as a tiny 1.2 mm tick and returns `None` (suppressing any callout balloon). | **Low–Medium.** **Fix:** Classify `SAFETY-DISC` separately (or as an inline device/rupture-disc symbol) and return its midpoint anchor so it receives a proper callout and distinct symbol. |
| **V6** | **Standalone `MESSAGE` records never render (dead code)** (`V15/14-messages.md`: standalone `MESSAGE*` with `CO-ORDS` and `TEXT` plots an annotation on the isometric). | `render.py:2335-2340` implements `elif cls == "MESSAGE":`, but `render_pdf` (`render.py:1275`) iterates `pipeline.real_components()`, which filters out `MESSAGE` because `"MESSAGE"` is in `CONNECTION_RECORD_PREFIXES`. That branch is completely unreachable. | **Low.** **Fix:** Either render standalone `MESSAGE*` items in a dedicated pass over `pipeline.components` (like `flow.py` does for `FLOW-ARROW`) or remove the dead branch until full message enclosure rendering is added. |

> **Spec Discrepancy Note (`VG**` vs `VT**` Valve SKEYs):** `V15/08-component-types-and-skeys.md` line 11 contains a prose example stating *"VGFL to define a gate valve"*, whereas Hexagon's authoritative *Isogen Symbol Key (SKEY) Definitions Reference* (cited in `pcf2iso/references/render_spec.md:687`) defines **`VG**` = Globe Valve** and **`VT**` = Gate Valve**. `pcf2iso` (`skeys.py:96-103`) follows the SKEY Definitions Reference (`VG = GLOBE`, `VT = GATE`), which is standard Isogen behavior and **not** a violation.

---

## 2. Notable Gaps & Partial Spec Coverage

Valid PCF V13/V15 constructs that `pcf2iso` preserves losslessly on parse/write, but currently ignores or simplifies during rendering, weld derivation, dimensioning, or BOM/cutlist calculation:

### 2A. Parser, Structure & Associations
- **Component-associated information items (col 5)** (`V15/13-information-items.md`, `V15/14-messages.md`): Indented `MESSAGE*`, `END-CONNECTION-*`, and `END-POSITION-*` inside a parent component without `CO-ORDS` are stored verbatim as `AttrLine`s but not interpreted.
- **Superseded indented child components** (`V15/94-appendix-superseded-syntax.md`): Legacy indented `GASKET`, `BOLT`, `WELD` under a parent component are kept verbatim as `AttrLine`s rather than child records.
- **`ADDITIONAL-ITEM` associated material items** (`V15/12-associated-components.md`): Chains, jacking bolts, drip rings, interlocks with `ITEM-GROUP`, `QUANTITY`, `LENGTH`, `SIZE`, `MASTER-COMPONENT-IDENTIFIER` are not recognized as BOM additions; if placed at col 1 without coordinates they enter `real_components()` as `OTHER` with no geometry.
- **Explicit parent/child graph linking** (`V15/12-associated-components.md`): `COMPONENT-IDENTIFIER` and `MASTER-COMPONENT-IDENTIFIER` are now used by `flow.py`, but not yet by `ConnectivityGraph` (`geometry.py`), `welds.py`, or `dims.py` (which rely on positional proximity).
- **Tab normalization docstring mismatch** (`parser.py:6`): Docstring states *"tabs normalised to 4 spaces"*, but `parser.py` preserves raw tabs verbatim (good for lossless round-trip, though tabs are disallowed by `V15/04-pcf-content-and-syntax.md`).

### 2B. Coordinates, Units & Attributes
- **Weight & bolt unit headers** (`V15/05-pcf-header-syntax.md`): `UNITS-WEIGHT` (`KGS`/`LBS`), `UNITS-WEIGHT-LENGTH` (`INCH`/`METER`/`METRE`/`FEET`), `UNITS-BOLT-DIA`, `UNITS-BOLT-LENGTH`, `UNITS-ROTATION`, and `UNITS-STIFFNESS` are preserved in `header_lines` but not applied. BOM `weight` sums raw `WEIGHT` numbers without converting units or multiplying `UNITS-WEIGHT-LENGTH` per-length pipe weights; tonnage syntax (`22T5` per `V13/08` p. 211) returns `None`.
- **`END-POINT` gender & per-end insulation/tracing overrides** (`V15/10-coordinates.md`): `MALE`/`FEMALE`/`UNSPECIFIED` and `INSULATION-SINGLE`/`ON`/`OFF`, `TRACING-SINGLE`/`DOUBLE`/`TREBLE`/`QUADRUPLE`/`ON`/`OFF` are parsed into `Point.flags` but unused.
- **`STATUS` visual & dimensioning control** (`V15/07-component-attributes.md`): `DOTTED-DIMENSIONED`, `DOTTED-UNDIMENSIONED`, and `UNDIMENSIONED` are ignored — all components render solid and remain eligible for auto-dimensioning.
- **Native `INSULATION ON` and `TRACING` attributes** (`V15/11-allowable-attributes.md`): Component-level `INSULATION ON` and `TRACING ON|SINGLE|DOUBLE|TREBLE|QUADRUPLE` do not trigger insulation/tracing graphics (insulation envelopes only draw when opt-in `--add-insulation` is passed).
- **Spec-change messages** (`V15/06-pipeline-header-information.md`, `V15/11-allowable-attributes.md`): Pipeline vs. component overrides of `PIPING-SPEC`, `INSULATION-SPEC`, `TRACING-SPEC`, `PAINTING-SPEC`, `MISC-SPEC1..5` do not emit spec-change callouts.
- **`MATERIAL-IDENTIFIER-BRANCH1/2` and `ITEM-CODE-BRANCH1/2`** (`V15/18-material-attributes.md`, `V13/08` p. 195): Separate branch material codes on fabricated tees/crosses are not expanded in `_build_bom()`.

### 2C. Components & Symbols
- **Single-point `CLAMP` (without movement)** (`V15/82-component-clamp.md`, `V15/93-special-types-of-joint.md`): `CLVT`/`CLGY` clamps with a single `END-POINT` classify as `COUPLING`, whose renderer (`render.py:2276`) requires `len(eps) >= 2` and therefore draws nothing.
- **`SUPPORT` directional SKEYs & attributes** (`V15/81-component-support.md`, `V13/20-topic-supports.md`): All `SUPPORT` records draw as a generic 1.6 mm square (`render.py:2292-2299`), ignoring `SKEY` (`ANCH`, `DUCK`, `GUID`, `HANG`, `SKID`, `SPRG`, `SLVE`), `SUPPORT-DIRECTION`, `DIRECTION`, and pipe-stress attributes (`STIFFNESS-*`, `GAP-*`, etc.).
- **`REINFORCEMENT-PAD` & `PENETRATION-PLATE`** (`V15/83`, `V15/84`): Classified as `SUPPORT` (`skeys.py:72`) and drawn as generic 1.6 mm squares instead of pad/plate symbols.
- **`DIRECTION` compound orientation notes** (`V13/08` p. 205): Non-primary orientation strings (e.g., `DIRECTION SOUTH 45 WEST`, common on skewed valve spindles and eccentric reducers in the production corpus) are not printed.
- **Multi-axis `BEND`** (`V15/20-extraction-techniques.md`): `render.py:2204` correctly chains multiple `CENTRE-POINT`s (`[eps[0], *corners, eps[1]]`), which is great, though `dims.py:_elbow_corner` only extracts `centre_points[0]`.

### 2D. Welds & Cut Lengths
- **`REPEAT-WELD-IDENTIFIER`** (`V13/20-topic-welds.md` p. 161): Ignored; `derive_welds` always numbers sequentially `1..N`.
- **Non-cut-piece-breaking welds (`WWCP`, `WSCP`, `WOCP`)** (`V13/20-topic-welds.md` p. 168): Categorized properly in `welds.py`, but `cutlist.py` does not merge adjoining `PIPE` segments across them.
- **Support & trunnion weld SKEYs (`ZSP1`, `ZTN1-3`, `ZTR1-3`, `ZEP1-2`)** (`V13/20-topic-supports.md` pp. 127–128): Treated as generic explicit welds without support-weld grouping.
- **Glued/fusion joints (`**GL`)** (`V15/93-special-types-of-joint.md`): Spec states welds are shown graphically without weld numbers; not differentiated.
- **`detect_ffw` non-weld connection filter** (`welds.py:42`): `_NON_WELD_CONNECTIONS = {"FL", "SC", "CP"}` omits `PF`, `CL`, `FA`, `GL`.
- **Cut-length attributes** (`V13/08` pp. 204–210, `V15/17`): `FLANGE-CUT-PLUS`, `FLANGE-CUT-MINUS`, `WELDING-ALLOWANCE EP1|EP2|BOTH`, single-token `CUT-PIECE-ALLOWANCE <val>`, and `PIPE-BREAK` cut-length accumulation are not applied in `cutlist.py`.

### 2E. Continuations, Terminations & Information Items
- **`END-CONNECTION-EQUIPMENT` & `NOZZLE`** (`V13/23-topic-end-connection-position-types.md` pp. 176–177): Spec outputs `CONN TO <CONNECTION-REFERENCE>`; `continuations.py:163` skips equipment/nozzle connections.
- **`END-CONNECTION-JACKET` & `END-CONNECTION-CORE`** (`V13/23` pp. 177–178): Ignored (`CONT JACKET` / `CONT CORE` not rendered).
- **`END-POSITION-VENT` & `END-POSITION-DRAIN`** (`V13/23` p. 175): Treated as silent stop points; `VENT` / `DRAIN` default labels are not printed.
- **Other V15 Information Items** (`V15/14`, `15`, `16`, `17`): `MESSAGE-*` enclosure shapes (square, pointed, round, circle, triangle, diamond, double-circle, ellipse, `$` line breaks, `@` padding), `TML` (enclosures, `TAG`, `TEXT`), `REFERENCE-DIMENSION*`, `FLOOR-SYMBOL`, `WALL-SYMBOL`, `INSULATION-SYMBOL`, `LOCATION-POINT`, `BIP-IDENTIFIER`, `INDUCTION-START`/`END`, `ISO-SPLIT-POINT`, `SPOOL-IDENTIFIER`, `SYSTEM-SPLIT`, and `BYPASS-CLOSURE-POINT` are now cleanly excluded from physical BOM/welds/dims, but are not yet graphically rendered.

### 2F. Native Single-PCF Jacketed Piping Constructs
- While `pcf2iso` has strong external `--jacket` support (see §3 below), native single-PCF Isogen jacket syntax (`V13/20-topic-jacket-core-pipelines.md` pp. 144–155) — `JACKET-SPEC`, `JACKET-POINT` on 3-port `FLANGE` (`JFWN`/`JFSO`), `JACKET-COMPONENTS` section separation, and `JACKET-CONNECTION` jumper records — is not natively interpreted inside a single PCF file.

---

## 3. Above-and-Beyond Extensions (Non-Contradictory)

These features intentionally go beyond the base Hexagon PCF specification to serve shop fabrication workflows, real-world CAD exporter dialects, and computer-vision benchmarking. None contradict the PCF standard:

1. **Jacketed Piping Single-Sheet Overlay (`src/pcf/jacket.py`, `--jacket`)**:
   - **Spec verification:** Jacketed piping **is** officially part of the PCF V13/V15 standard (`V15/06` `JACKET-SPEC`, `V15/44` `JACKET-POINT`/`JFWN`/`JFSO`, `V15/20` §Jacket and Core Pipelines, `V13/20-topic-jacket-core-pipelines.md` pp. 144–155), where Isogen extracts separate core and jacket drawings.
   - **Extension:** `pcf2iso`'s `--jacket JACKET.pcf` overlays pipeline 0 of a separate jacket PCF onto the core spool drawing as a shaded orange band with tapered caps, filled olet wedges, trailing jacket BOM rows, and `OLET C-C` dimensions. This is a clean, opt-in shop-drawing extension that does not conflict with standard PCF parsing or rendering.
2. **Real-World CAD/Revit Exporter Dialect Support**:
   - Modeled root-gap welds exported as short `COUPLING` records (`SKEY COCP`, `ITEM-DESCRIPTION Shop Weld - .0625` / `Field Weld - ...`) (`welds.py`, `skeys.py:is_weld_coupling`).
   - Weld-neck flanges exported as `COUPLING` records (`skeys.py:looks_like_flange`).
   - Trade-name branch fittings (`WELDOLET`, `SOCKOLET`, `THREDOLET`, `NIPOLET`, `LATROLET`) (`skeys.py:59`).
   - Zero-length `MISC-COMPONENT` flow/slope arrow annotations filtered from BOM and dimension landmarks (`skeys.py:is_annotation_symbol`, `dims.py:_is_run_terminus`).
3. **Opt-In Sheet Themes & Visual Customization (`src/pcf/themes.py`)**:
   - Themes (`classic`, `isogen`, `refinery_ta`, `euro_grid`, `simplified_redliner`, `hand_drawn_grid`), `bom_side` (`left`/`right`), `ink_color`, `color_cad_layers`, `weld_mark_style`, `spool_scale` / `spool_offset_x` / `spool_offset_y`, `line_weight_scale`, `dimension_font_scale`.
4. **Opt-In Benchmark & Vision-Training Flags**:
   - `--show-iso-grid`, `--hide-weld-symbols`, `--add-flow-arrows` (now automatically suppressed when native PCF flow arrows exist), `--add-continuations`, `--add-insulation`, `--add-pipe-supports`, `--heavy-dim-arrows`, `--blank-bom`, `--add-clutter`, `--add-distractors`, `--add-redlines`.
   - Verified to preserve ground-truth weld coordinates and weld counts (`_welds.csv`).
5. **Fabrication Layout, Splitting & Tracking Workflow**:
   - Monotonic not-to-scale (`NTS`) axis warp + fitting-first valve legibility pass; 45° flat-run visual skew (`--skew-deg`).
   - Cross-sheet continuation resolution naming the next rendered drawing sheet (`continuations.py`).
   - Four-way splitting (`none`, `key`, `distance`, `hybrid` with inter-spool field-weld declarations), deterministic weld numbering, revision reconciliation (`tracking.py`, `map_item_id`), editable `.dims.json` sidecar, and `--ffw-allow` / `--sw-pullback` / `--ffw-as-shop`.
