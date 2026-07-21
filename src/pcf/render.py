"""Rules-based single-line isometric PDF rendering with weld capture.

Projection: true isometric. After the plan is oriented (north axis + view
quadrant), East contributes (+cos30, +sin30), North (+cos30, -sin30), and
Up (0, -1) in page space (y grows downward, matching PDF coordinates), so
elevation always draws straight up and both plan axes draw at 30 degrees.

Symbols are dispatched per component class using the conventions proven in
the wmdb renderers: pipes are single lines, elbows turn at their
centre-point corner, valves are bow-ties with subtype decorations, flanges
are perpendicular bars, reducers are trapezoids (eccentric ones keep their
FLAT-DIRECTION side flat), olets branch off the header centreline.

Welds are drawn as small filled dots only -- their numbered balloons live
in the weld-tracking system as a separate overlay layer, not on the sheet.
Every weld's page x/y (mm, top-left origin) is still captured during the
same layout pass that draws the dot, so the weld-map upload keeps working;
positions are never re-measured from the PDF.

Component callouts: non-pipe items get a square item-number box with a
leader; pipe pieces are labelled in place with their cut-list name (e.g.
"2A") and no leader. If the BOM or cut-list table overflows the sheet a
loud "SPLIT SHEET" warning is drawn and reported.

Dimensional callouts have isometric skew: leader bars and dimension lines
run along projected world axes so every dimension lies on an isometric
plane. Point pairs that are not axis-aligned are decomposed into a dashed
offset rectangle (one plane) or cuboid (three axes) whose legs are
dimensioned individually on the least-colliding side.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date as _date
from itertools import permutations
from pathlib import Path

from . import geometry
from .cutlist import CutPiece, build_cutlist
from .dims import (_MIN_DIM_FRACTION, Dimension, infer_dimensions,
                   load_sidecar, merge_with_sidecar)
from .model import Component, PcfDocument
from .skeys import classify, is_slip_on_flange, valve_subtype
from .units import bore_to_nps, coord_to_inch_factor, format_feet_inches, format_nps
from .welds import Weld, derive_welds

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]

_COS30 = math.cos(math.radians(30))
_SIN30 = math.sin(math.radians(30))

_PAPERS = {
    "tabloid": (431.8, 279.4),   # 11x17 - the industry standard iso sheet
    "a3": (420.0, 297.0),
    "letter": (279.4, 215.9),
    "a4": (297.0, 210.0),
}

_QUADRANT_INDEX = {"NE": 0, "NW": 1, "SW": 2, "SE": 3}


@dataclass
class RenderOptions:
    # 11x17 (tabloid/ledger) is the construction-industry standard iso sheet.
    paper: str = "tabloid"
    north_axis: str = "Y"            # Y | X | Y-decreasing | X-decreasing
    quadrant: str = "NE"             # NE | NW | SW | SE
    logo_path: str | None = None
    company_lines: list[str] = field(default_factory=list)
    project: str = ""
    job: str = ""
    drawing_no: str = ""
    revision: str = "0"
    date: str = ""
    requirements: list[str] = field(default_factory=list)
    # Numbered NOTES block on the drawing face, e.g. ["PWHT REQUIRED",
    # "CRITICAL CHECK VALVE INSPECTION REQUIRED"].
    notes: list[str] = field(default_factory=list)
    # DRAWING PROPERTIES title-block column, e.g. {"LINE SPEC": "CS150",
    # "MATERIAL": "A106-B"}. Insertion order is print order.
    properties: dict[str, str] = field(default_factory=dict)
    show_dimensions: bool = True
    show_bom: bool = True
    show_cut_table: bool = True
    detect_ffw: bool = False
    dims_sidecar: str | None = None  # read overrides from here when set
    # Callout crowding: 1.0 = default spacing, 1.35 = one "spread out" step,
    # 0.74 = one "pack closer" step. Clamped to [0.4, 3.0] at render time.
    # Controls the leadered material (item-number) callouts; weld dots and
    # in-place pipe labels are fixed to geometry and never move.
    balloon_spread: float = 1.0
    # Schematic (not-to-scale) drawing: pipe/nipple runs are compressed or
    # stretched so every visible span lands between nts_min_mm and nts_max_mm
    # on the page, and the sheet is stamped NOT TO SCALE. This warps ONLY the
    # picture -- cut lengths, BOM totals, and dimension text are computed from
    # the true 3D model and never change.
    not_to_scale: bool = True
    nts_min_mm: float = 8.0
    nts_max_mm: float = 70.0


@dataclass
class WeldPosition:
    number: int
    label: str
    joint: str | None
    nps: str
    x_mm: float          # weld dot, page mm (top-left origin) -- the anchor
    y_mm: float          # the weld-tracking overlay places its own balloon
    world_x: float
    world_y: float
    world_z: float
    pipeline: str
    description: str | None
    neighbors: str
    uci: str = ""        # UNIQUE-COMPONENT-IDENTIFIER of the weld record


@dataclass
class BomLine:
    item: str
    description: str
    nps: str
    cls: str             # component class (PIPE, VALVE, FLANGE, ...)
    qty: int
    length_in: float     # total length for PIPE rows (inches); 0 otherwise
    weight: float
    ucis: str = ""       # ";"-joined UNIQUE-COMPONENT-IDENTIFIERs in the row


@dataclass
class Callout:
    item: str            # item-code (material) or cut label (pipe)
    kind: str            # "material" | "pipe"
    x_mm: float          # label centre, page mm
    y_mm: float
    anchor_x_mm: float   # component the callout points at
    anchor_y_mm: float
    leadered: bool


@dataclass
class RenderResult:
    pdf_path: Path
    page_width_mm: float
    page_height_mm: float
    welds: list[WeldPosition]
    dimensions: list[Dimension]
    cut_pieces: list[CutPiece]
    bom: list[BomLine] = field(default_factory=list)
    callouts: list[Callout] = field(default_factory=list)
    bom_truncated: bool = False
    cut_truncated: bool = False
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Projection


def _orient_plan(x: float, y: float, north_axis: str) -> tuple[float, float]:
    """Map PCF plan coordinates to (east, north)."""
    axis = north_axis.upper()
    if axis == "Y":
        return x, y
    if axis == "X":
        return -y, x
    if axis == "Y-DECREASING":
        return -x, -y
    if axis == "X-DECREASING":
        return y, -x
    return x, y


def _rotate_quadrant(e: float, n: float, quadrant: str) -> tuple[float, float]:
    k = _QUADRANT_INDEX.get(quadrant.upper(), 0)
    for _ in range(k):
        e, n = n, -e
    return e, n


class Projector:
    def __init__(self, options: RenderOptions):
        self.north_axis = options.north_axis
        self.quadrant = options.quadrant
        # Optional not-to-scale warp: a monotonic per-axis world-coordinate
        # remap applied before projection. Directions and topology survive;
        # only drawn span lengths change.
        self.warp = None
        # Page transform, set by fit():
        self.scale = 1.0
        self.offset = (0.0, 0.0)

    def raw(self, p: Vec3) -> Vec2:
        if self.warp is not None:
            p = self.warp(p)
        e, n = _orient_plan(p[0], p[1], self.north_axis)
        e, n = _rotate_quadrant(e, n, self.quadrant)
        sx = (e + n) * _COS30
        sy = (e - n) * _SIN30 - p[2]
        return (sx, sy)

    def fit(self, points: list[Vec3], region: tuple[float, float, float, float]) -> None:
        """Scale/centre the projection into a page-mm region (x, y, w, h)."""
        projected = [self.raw(p) for p in points]
        xs = [p[0] for p in projected]
        ys = [p[1] for p in projected]
        span_x = max(xs) - min(xs) if xs else 1.0
        span_y = max(ys) - min(ys) if ys else 1.0
        span_x = max(span_x, 1e-6)
        span_y = max(span_y, 1e-6)
        rx, ry, rw, rh = region
        margin = 0.82  # leave room for balloons and dimensions
        self.scale = min(rw * margin / span_x, rh * margin / span_y)
        cx = (max(xs) + min(xs)) / 2 if xs else 0.0
        cy = (max(ys) + min(ys)) / 2 if ys else 0.0
        self.offset = (rx + rw / 2 - cx * self.scale, ry + rh / 2 - cy * self.scale)

    def page(self, p: Vec3) -> Vec2:
        sx, sy = self.raw(p)
        return (sx * self.scale + self.offset[0], sy * self.scale + self.offset[1])

    def north_arrow_angle(self) -> float:
        """Screen angle (degrees, CCW from +x) of the north direction."""
        e, n = _rotate_quadrant(0.0, 1.0, self.quadrant)
        sx = (e + n) * _COS30
        sy = (e - n) * _SIN30
        return math.degrees(math.atan2(-sy, sx))


# ---------------------------------------------------------------------------
# Not-to-scale warp
#
# Schematic isometrics compress long runs and stretch short nipples so the
# drawing stays readable. The warp is a monotonic piecewise-linear remap of
# each world axis: the gap between adjacent coordinate planes is clamped so
# its projected length lands in [nts_min_mm, nts_max_mm]. Monotonic per-axis
# mapping preserves topology exactly -- everything that touched still
# touches, parallel runs stay parallel and ordered -- while sub-gap features
# (modelled 1/16" weld root gaps) are left untouched so they don't balloon
# into visible openings. RENDERING ONLY: cut lengths, BOM totals, and
# dimension text are always computed from the true model coordinates.

_NTS_ITERATIONS = 3
# World gaps at or below this (inches) are never stretched: weld root gaps
# and other modelling artifacts must stay visually negligible.
_NTS_TINY_INCHES = 0.30


def _build_nts_warp(points: list[Vec3], scale: float, min_mm: float,
                    max_mm: float, tiny_world: float):
    """Monotonic per-axis remap; distances are clamped via the current page
    scale (mm targets / scale = world-unit targets)."""
    from bisect import bisect_right

    min_world = min_mm / scale
    max_world = max(max_mm, min_mm) / scale
    axes: list[tuple[list[float], list[float]]] = []
    for ax in range(3):
        vals = sorted({round(p[ax], 6) for p in points})
        src = [vals[0]]
        dst = [vals[0]]
        for v in vals[1:]:
            gap = v - src[-1]
            if gap > tiny_world:
                gap = min(max(gap, min_world), max_world)
            src.append(v)
            dst.append(dst[-1] + gap)
        axes.append((src, dst))

    def _remap(src: list[float], dst: list[float], v: float) -> float:
        if v <= src[0]:
            return dst[0] + (v - src[0])
        if v >= src[-1]:
            return dst[-1] + (v - src[-1])
        i = bisect_right(src, v)
        span = src[i] - src[i - 1]
        t = (v - src[i - 1]) / span if span > 0 else 0.0
        return dst[i - 1] + t * (dst[i] - dst[i - 1])

    def warp(p: Vec3) -> Vec3:
        return (_remap(axes[0][0], axes[0][1], p[0]),
                _remap(axes[1][0], axes[1][1], p[1]),
                _remap(axes[2][0], axes[2][1], p[2]))

    return warp


# ---------------------------------------------------------------------------
# 2D helpers


def _v2_sub(a: Vec2, b: Vec2) -> Vec2:
    return (a[0] - b[0], a[1] - b[1])


def _v2_add(a: Vec2, b: Vec2) -> Vec2:
    return (a[0] + b[0], a[1] + b[1])


def _v2_scale(a: Vec2, s: float) -> Vec2:
    return (a[0] * s, a[1] * s)


def _v2_len(a: Vec2) -> float:
    return math.hypot(a[0], a[1])


def _v2_norm(a: Vec2) -> Vec2:
    mag = _v2_len(a)
    if mag < 1e-9:
        return (0.0, 0.0)
    return (a[0] / mag, a[1] / mag)


def _v2_perp(a: Vec2) -> Vec2:
    return (-a[1], a[0])


def _v2_mid(a: Vec2, b: Vec2) -> Vec2:
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


def _cap_height_mm(font_pts: float) -> float:
    """Helvetica digit cap-height in mm (pt -> mm is 0.3528)."""
    return font_pts * 0.3528 * 0.72


# ---------------------------------------------------------------------------
# Renderer


class _Canvas:
    """Thin drawing wrapper over fpdf2 with collision tracking for labels."""

    def __init__(self, pdf, bounds: tuple[float, float, float, float] | None = None,
                 spread: float = 1.0):
        self.pdf = pdf
        self.label_boxes: list[tuple[float, float, float, float]] = []
        # Solid geometry drawn so far; dimension placement scores candidate
        # positions against these segments to pick the least-colliding side.
        self.segments: list[tuple[Vec2, Vec2]] = []
        self.bounds = bounds  # labels are kept inside this (x, y, w, h)
        # Balloon crowding control: >1 pushes labels further apart with
        # longer leaders, <1 packs them tighter and tolerates near-touching.
        self.spread = spread
        self.pad = 0.6 * spread

    def line(self, a: Vec2, b: Vec2, width: float = 0.4, record: bool = True) -> None:
        self.pdf.set_line_width(width)
        self.pdf.line(a[0], a[1], b[0], b[1])
        if record:
            self.segments.append((a, b))

    def dashed(self, a: Vec2, b: Vec2, width: float = 0.2, dash: float = 1.2,
               record: bool = False) -> None:
        self.pdf.set_line_width(width)
        with self.pdf.local_context():
            self.pdf.set_dash_pattern(dash=dash, gap=dash * 0.8)
            self.pdf.line(a[0], a[1], b[0], b[1])
        if record:
            self.segments.append((a, b))

    def polyline(self, pts: list[Vec2], width: float = 0.4, close: bool = False,
                 record: bool = True) -> None:
        self.pdf.set_line_width(width)
        for p, q in zip(pts, pts[1:]):
            self.pdf.line(p[0], p[1], q[0], q[1])
        if close and len(pts) > 2:
            self.pdf.line(pts[-1][0], pts[-1][1], pts[0][0], pts[0][1])
        if record:
            self.segments.extend(zip(pts, pts[1:]))
            if close and len(pts) > 2:
                self.segments.append((pts[-1], pts[0]))

    def circle(self, centre: Vec2, r: float, width: float = 0.3, fill: bool = False) -> None:
        self.pdf.set_line_width(width)
        style = "DF" if fill else "D"
        self.pdf.ellipse(centre[0] - r, centre[1] - r, r * 2, r * 2, style=style)

    def dot(self, centre: Vec2, r: float = 0.8) -> None:
        self.pdf.ellipse(centre[0] - r, centre[1] - r, r * 2, r * 2, style="F")

    def text(self, pos: Vec2, message: str, size: float = 7.0, angle: float = 0.0,
             centred: bool = True) -> None:
        self.pdf.set_font("Helvetica", size=size)
        width = self.pdf.get_string_width(message)
        x, y = pos
        if angle:
            with self.pdf.rotation(angle, x, y):
                self.pdf.text(x - (width / 2 if centred else 0), y, message)
        else:
            self.pdf.text(x - (width / 2 if centred else 0), y, message)

    def place_label(self, anchor: Vec2, w: float, h: float, away_from: Vec2,
                    min_leader: float = 5.0) -> Vec2:
        """Find a label centre near anchor that avoids earlier labels."""
        direction = _v2_norm(_v2_sub(anchor, away_from))
        if direction == (0.0, 0.0):
            direction = (0.7071, -0.7071)
        leader = min_leader * self.spread
        step = 2.5 * self.spread
        distance = leader
        for attempt in range(24):
            candidate = _v2_add(anchor, _v2_scale(direction, distance))
            candidate = self._clamp(candidate, w, h)
            box = (candidate[0] - w / 2, candidate[1] - h / 2, w, h)
            if not any(_boxes_overlap(box, other, self.pad)
                       for other in self.label_boxes):
                self.label_boxes.append(box)
                return candidate
            distance += step
            if attempt == 11:
                # Half the budget spent: try the opposite side.
                direction = _v2_scale(direction, -1.0)
                distance = leader
        fallback = self._clamp(anchor, w, h)
        self.label_boxes.append((fallback[0] - w / 2, fallback[1] - h / 2, w, h))
        return fallback

    def _clamp(self, pos: Vec2, w: float, h: float) -> Vec2:
        if self.bounds is None:
            return pos
        bx, by, bw, bh = self.bounds
        x = min(max(pos[0], bx + w / 2), bx + bw - w / 2)
        y = min(max(pos[1], by + h / 2), by + bh - h / 2)
        return (x, y)


def _boxes_overlap(a: tuple[float, float, float, float],
                   b: tuple[float, float, float, float],
                   pad: float = 0.6) -> bool:
    return not (
        a[0] + a[2] + pad < b[0] or b[0] + b[2] + pad < a[0]
        or a[1] + a[3] + pad < b[1] or b[1] + b[3] + pad < a[1]
    )


def render_pdf(
    doc: PcfDocument,
    output_path: str | Path,
    options: RenderOptions | None = None,
) -> RenderResult:
    try:
        from fpdf import FPDF
    except ImportError as exc:  # pragma: no cover
        raise ImportError(
            "fpdf2 is required for PDF rendering: pip install fpdf2"
        ) from exc

    options = options or RenderOptions()
    output_path = Path(output_path)
    warnings: list[str] = []

    page_w, page_h = _PAPERS.get(options.paper.lower(), _PAPERS["tabloid"])
    pdf = FPDF(orientation="landscape" if page_w >= page_h else "portrait",
               unit="mm", format=(page_h, page_w) if page_w >= page_h else (page_w, page_h))
    pdf.set_auto_page_break(False)
    pdf.add_page()
    pdf.set_text_color(0, 0, 0)
    pdf.set_draw_color(0, 0, 0)

    # ---- layout regions -------------------------------------------------
    border = 6.0
    bom_w = page_w * 0.24 if options.show_bom else 0.0
    title_h = page_h * 0.16
    draw_region = (
        border + 2, border + 2,
        page_w - 2 * border - bom_w - 4,
        page_h - 2 * border - title_h - 4,
    )
    spread = max(0.4, min(3.0, options.balloon_spread))
    canvas = _Canvas(pdf, bounds=draw_region, spread=spread)

    comps: list[tuple[Component, str]] = []
    for pipeline in doc.pipelines:
        for comp in pipeline.real_components():
            comps.append((comp, pipeline.reference))
    if not comps:
        raise ValueError("document contains no drawable components")

    all_points = [p.xyz for comp, _ in comps for p in comp.all_points()]

    projector = Projector(options)
    projector.fit(all_points, draw_region)

    if options.not_to_scale and len(all_points) > 1:
        # Fixed-count iteration: the warp targets depend on the page scale
        # and the scale depends on the warped extents, so refit a few times.
        # Deterministic -- same model and options always converge identically.
        tiny_world = _NTS_TINY_INCHES / coord_to_inch_factor(doc.units_coords)
        for _ in range(_NTS_ITERATIONS):
            projector.warp = _build_nts_warp(
                all_points, projector.scale,
                options.nts_min_mm, options.nts_max_mm, tiny_world)
            projector.fit(all_points, draw_region)

    draw_centre = (draw_region[0] + draw_region[2] / 2,
                   draw_region[1] + draw_region[3] / 2)

    # ---- symbol pass -----------------------------------------------------
    anchors: dict[int, Vec2] = {}
    for idx, (comp, _ref) in enumerate(comps):
        try:
            anchor = _draw_component(canvas, projector, comp, doc)
        except Exception as exc:  # defensive: a bad record must not kill the sheet
            warnings.append(f"component {idx} ({comp.type}): not drawn ({exc})")
            anchor = None
        if anchor is not None:
            anchors[idx] = anchor

    # ---- welds (dots only) ------------------------------------------------
    # The numbered balloons are drawn as an overlay layer by the weld-tracking
    # system, not on the sheet -- but every weld's page position is still
    # captured here so the weld-map upload has something to anchor to.
    welds = derive_welds(doc, detect_ffw=options.detect_ffw)
    weld_positions: list[WeldPosition] = []
    for weld in welds:
        dot = projector.page(weld.xyz)
        canvas.dot(dot, r=0.9)
        nps = format_nps(bore_to_nps(weld.bore, doc.units_bore)) if weld.bore else "?"
        weld_positions.append(WeldPosition(
            number=weld.number, label=weld.label, joint=weld.joint, nps=nps,
            x_mm=round(dot[0], 2), y_mm=round(dot[1], 2),
            world_x=weld.x, world_y=weld.y, world_z=weld.z,
            pipeline=weld.pipeline, description=weld.description,
            neighbors=" | ".join(weld.neighbors),
            uci=weld.uci or "",
        ))

    # ---- notes (before dims/callouts so both route around the block) -------
    if options.notes:
        _draw_notes(canvas, options.notes, draw_region)

    # ---- NOT TO SCALE stamp (registered early so callouts route around) ----
    if options.not_to_scale:
        _draw_nts_stamp(canvas, draw_region)

    # ---- dimensions --------------------------------------------------------
    dimensions: list[Dimension] = []
    if options.show_dimensions:
        dimensions = infer_dimensions(doc)
        if options.dims_sidecar:
            dimensions = merge_with_sidecar(dimensions, load_sidecar(options.dims_sidecar))
        # Legs shorter than the dims module's readability threshold are
        # treated as zero when classifying a dimension as axis-aligned /
        # planar offset / 3D offset.
        box = geometry.bounding_box(all_points)
        diag = geometry.dist(box[0], box[1]) if box else 1.0
        min_leg = max(diag * _MIN_DIM_FRACTION, 1e-9)
        for dim in dimensions:
            if dim.suppressed:
                continue
            _draw_dimension(canvas, projector, dim, doc.units_coords,
                            draw_centre, min_leg)

    # ---- callouts -----------------------------------------------------------
    bom_rows = _build_bom(doc, comps)
    cut_pieces = build_cutlist(doc)
    pipe_labels = {c.comp_index: c.label
                   for c in cut_pieces if c.comp_index is not None}
    callouts: list[Callout] = []
    if options.show_bom:
        callouts = _draw_callouts(canvas, projector, comps, anchors,
                                  bom_rows, pipe_labels, draw_centre)

    # ---- furniture ----------------------------------------------------------
    _draw_border(canvas, page_w, page_h, border)
    _draw_north_arrow(canvas, projector, (draw_region[0] + 8, draw_region[1] + 10))
    bom_truncated = cut_truncated = False
    if options.show_bom:
        bom_truncated, cut_truncated = _draw_bom_panel(
            canvas, bom_rows, cut_pieces, welds, doc,
            x=page_w - border - bom_w, y=border + 2,
            w=bom_w - 2, h=page_h - 2 * border - title_h - 4,
            show_cut_table=options.show_cut_table)
    if bom_truncated or cut_truncated:
        which = " & ".join(name for name, hit in
                           (("BOM", bom_truncated), ("CUT LIST", cut_truncated)) if hit)
        warnings.append(f"{which} truncated on the sheet -- split this drawing "
                        "into smaller spools")
        _draw_overflow_warning(canvas, draw_region, which)
    _draw_title_block(canvas, doc, options, x=border, y=page_h - border - title_h,
                      w=page_w - 2 * border, h=title_h)

    pdf.output(str(output_path))

    bom_lines = [
        BomLine(item=str(r["item"]), description=r["description"], nps=r["nps"],
                cls=r["class"], qty=r["qty"], length_in=round(r["length_in"], 3),
                weight=round(r["weight"], 3),
                ucis=";".join(sorted(r["_ucis"])))
        for r in sorted(bom_rows.values(), key=lambda r: _item_sort_key(r["item"]))
    ]

    return RenderResult(
        pdf_path=output_path,
        page_width_mm=page_w,
        page_height_mm=page_h,
        welds=weld_positions,
        dimensions=dimensions,
        cut_pieces=cut_pieces,
        bom=bom_lines,
        callouts=callouts,
        bom_truncated=bom_truncated,
        cut_truncated=cut_truncated,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Component symbols


def _draw_component(canvas: _Canvas, proj: Projector, comp: Component,
                    doc: PcfDocument) -> Vec2 | None:
    cls = classify(comp.type)
    eps = [proj.page(p.xyz) for p in comp.end_points]
    cps = [proj.page(p.xyz) for p in comp.centre_points]
    b1s = [proj.page(p.xyz) for p in comp.branch1_points]
    b2s = [proj.page(p.xyz) for p in comp.branch2_points]
    cos = [proj.page(p.xyz) for p in comp.co_ords]
    pps = [proj.page(p.xyz) for p in comp.port_points]

    if cls == "PIPE":
        if len(eps) >= 2:
            canvas.line(eps[0], eps[1], width=0.55)
            return _v2_mid(eps[0], eps[1])

    elif cls == "ELBOW":
        if len(eps) >= 2:
            corners = cps if cps else [_v2_mid(eps[0], eps[1])]
            chain = [eps[0], *corners, eps[1]]
            canvas.polyline(chain, width=0.55)
            branch = b1s[0] if b1s else None
            if branch is not None and corners:
                canvas.line(corners[0], branch, width=0.55)
            return corners[0]

    elif cls == "TEE":
        anchor = None
        if len(eps) >= 2:
            canvas.line(eps[0], eps[1], width=0.55)
            anchor = _v2_mid(eps[0], eps[1])
        centre = cps[0] if cps else anchor
        if centre is not None:
            for branch in (*b1s, *b2s):
                canvas.line(centre, branch, width=0.55)
            anchor = centre
        return anchor

    elif cls == "OLET":
        centre = cps[0] if cps else (eps[0] if eps else None)
        branch = b1s[0] if b1s else (eps[1] if len(eps) > 1 else None)
        if centre is not None and branch is not None:
            canvas.line(centre, branch, width=0.55)
            canvas.circle(centre, 0.8, width=0.3)
            return _v2_mid(centre, branch)
        if centre is not None:
            canvas.circle(centre, 0.8, width=0.3)
            return centre

    elif cls == "VALVE":
        if len(eps) >= 2:
            mid = cps[0] if cps else _v2_mid(eps[0], eps[1])
            _draw_valve(canvas, eps, mid, comp)
            return mid

    elif cls == "FLANGE":
        if len(eps) >= 2:
            _draw_flange(canvas, eps[0], eps[1], comp)
            return _v2_mid(eps[0], eps[1])
        if len(eps) == 1:
            _draw_bar(canvas, eps[0], (1.0, 0.0), 1.8)
            return eps[0]

    elif cls == "REDUCER":
        if len(eps) >= 2:
            _draw_reducer(canvas, proj, comp, eps)
            if b1s:
                canvas.line(_v2_mid(eps[0], eps[1]), b1s[0], width=0.55)
            return _v2_mid(eps[0], eps[1])

    elif cls == "GASKET":
        if len(eps) >= 2:
            _draw_bar(canvas, _v2_mid(eps[0], eps[1]),
                      _v2_norm(_v2_sub(eps[1], eps[0])), 1.2, width=0.25)
            return None  # gaskets are not ballooned on the face

    elif cls == "CAP":
        if eps:
            end = eps[0]
            axis = _v2_norm(_v2_sub(eps[0], eps[1])) if len(eps) > 1 else (1.0, 0.0)
            _draw_cap(canvas, end, axis)
            return end

    elif cls == "COUPLING":
        if len(eps) >= 2:
            span = _v2_len(_v2_sub(eps[1], eps[0]))
            desc = (comp.description or "").lower()
            if "weld" in desc and span < 3.0:
                return None  # weld couplings surface through weld derivation
            axis = _v2_norm(_v2_sub(eps[1], eps[0]))
            mid = _v2_mid(eps[0], eps[1])
            canvas.line(eps[0], eps[1], width=0.9)
            _draw_bar(canvas, mid, axis, 1.4)
            return mid

    elif cls == "SUPPORT":
        at = cos[0] if cos else (eps[0] if eps else None)
        if at is not None:
            size = 1.6
            canvas.polyline([
                (at[0] - size, at[1] - size), (at[0] + size, at[1] - size),
                (at[0] + size, at[1] + size), (at[0] - size, at[1] + size),
            ], width=0.3, close=True)
            return at

    elif cls in ("INSTRUMENT", "FILTER", "MULTIPORT"):
        if len(eps) >= 2:
            _draw_box_on_axis(canvas, eps[0], eps[1])
            return _v2_mid(eps[0], eps[1])
        if pps and cps:
            for pp in pps:
                canvas.line(cps[0], pp, width=0.4)
            canvas.circle(cps[0], 1.0, width=0.3)
            return cps[0]
        if eps and cos:
            canvas.dashed(eps[0], cos[0])
            canvas.circle(cos[0], 1.6, width=0.3)
            return cos[0]

    elif cls == "BOLT":
        return None

    elif cls == "GAP":
        if len(eps) >= 2:
            canvas.dashed(eps[0], eps[1], width=0.3)
            return _v2_mid(eps[0], eps[1])

    elif cls == "CONNECTION":
        if cos:
            # Continuation flag: small open triangle + reference text.
            at = cos[0]
            canvas.circle(at, 1.1, width=0.25)
            ref = comp.get("PIPELINE-REFERENCE") or comp.get("CONNECTION-REFERENCE") or ""
            tail = comp.type.replace("END-CONNECTION-", "").replace("END-POSITION-", "")
            label = f"CONT. {ref}".strip() if ref else tail
            canvas.text((at[0], at[1] - 2.0), label, size=5.0)
        return None

    elif cls == "MESSAGE":
        if cos:
            message = comp.get("TEXT") or comp.get("MESSAGE") or ""
            if message:
                canvas.text(cos[0], message, size=5.5)
        return None

    else:
        if len(eps) >= 2:
            canvas.line(eps[0], eps[1], width=0.45)
            return _v2_mid(eps[0], eps[1])
        if eps and cps:
            canvas.line(eps[0], cps[0], width=0.45)
            return cps[0]
        if cos:
            canvas.dot(cos[0], r=0.7)
            return cos[0]

    return None


def _draw_bar(canvas: _Canvas, centre: Vec2, axis: Vec2, half_len: float,
              width: float = 0.45) -> None:
    perp = _v2_perp(axis)
    a = _v2_add(centre, _v2_scale(perp, half_len))
    b = _v2_add(centre, _v2_scale(perp, -half_len))
    canvas.line(a, b, width=width)


def _draw_flange(canvas: _Canvas, e0: Vec2, e1: Vec2, comp: Component) -> None:
    axis = _v2_norm(_v2_sub(e1, e0))
    canvas.line(e0, e1, width=0.55)
    half = 1.8
    if is_slip_on_flange(comp.description):
        half = 2.4
    # One bar per face; blind flanges get a solid double bar.
    _draw_bar(canvas, e0, axis, half)
    _draw_bar(canvas, e1, axis, half)
    if "BLIND" in comp.type.upper():
        _draw_bar(canvas, _v2_mid(e0, e1), axis, half, width=0.9)


def _draw_valve(canvas: _Canvas, eps: list[Vec2], mid: Vec2, comp: Component) -> None:
    half_w = 1.9
    for end in eps[:4]:
        axis = _v2_norm(_v2_sub(mid, end))
        perp = _v2_perp(axis)
        a = _v2_add(end, _v2_scale(perp, half_w))
        b = _v2_add(end, _v2_scale(perp, -half_w))
        canvas.polyline([a, mid, b, a], width=0.4)
    subtype = valve_subtype(comp.description, comp.skey)
    if subtype == "BALL":
        with canvas.pdf.local_context():
            canvas.pdf.set_fill_color(255, 255, 255)
            canvas.circle(mid, 1.1, width=0.35, fill=True)
    elif subtype == "GLOBE":
        canvas.dot(mid, r=1.0)
    elif subtype == "CHECK":
        axis = _v2_norm(_v2_sub(eps[1], eps[0])) if len(eps) > 1 else (1.0, 0.0)
        perp = _v2_perp(axis)
        tip = _v2_add(mid, _v2_scale(perp, -2.2))
        canvas.line(mid, tip, width=0.35)
        canvas.dot(tip, r=0.5)
    elif subtype == "BUTTERFLY":
        axis = _v2_norm(_v2_sub(eps[1], eps[0])) if len(eps) > 1 else (1.0, 0.0)
        perp = _v2_perp(axis)
        canvas.line(_v2_add(mid, _v2_scale(perp, 1.8)),
                    _v2_add(mid, _v2_scale(perp, -1.8)), width=0.7)
    elif subtype == "PLUG":
        canvas.polyline([
            (mid[0] - 1.1, mid[1] - 1.1), (mid[0] + 1.1, mid[1] - 1.1),
            (mid[0] + 1.1, mid[1] + 1.1), (mid[0] - 1.1, mid[1] + 1.1),
        ], width=0.35, close=True)
    elif subtype == "RELIEF":
        canvas.text((mid[0], mid[1] - 2.4), "PSV", size=5.0)


def _draw_reducer(canvas: _Canvas, proj: Projector, comp: Component,
                  eps: list[Vec2]) -> None:
    pts = comp.end_points
    bore0 = pts[0].bore or 0.0
    bore1 = pts[1].bore or 0.0
    large_first = bore0 >= bore1
    axis = _v2_norm(_v2_sub(eps[1], eps[0]))
    perp = _v2_perp(axis)
    big, small = (eps[0], eps[1]) if large_first else (eps[1], eps[0])
    half_big, half_small = 1.9, 0.9

    if "ECCENTRIC" in comp.type.upper():
        flat_dir = (comp.get("FLAT-DIRECTION") or "").upper()
        flat_vec: Vec3 = {
            "UP": (0, 0, 1), "DOWN": (0, 0, -1),
            "NORTH": (0, 1, 0), "SOUTH": (0, -1, 0),
            "EAST": (1, 0, 0), "WEST": (-1, 0, 0),
        }.get(flat_dir, (0, 0, -1))
        flat_screen = _v2_sub(proj.raw(flat_vec), proj.raw((0, 0, 0)))
        side = 1.0 if (flat_screen[0] * perp[0] + flat_screen[1] * perp[1]) >= 0 else -1.0
        flat_big = _v2_add(big, _v2_scale(perp, side * half_big))
        flat_small = _v2_add(small, _v2_scale(perp, side * half_big))
        slope_big = _v2_add(big, _v2_scale(perp, -side * half_big))
        slope_small = _v2_add(small, _v2_scale(perp, -side * half_small * 0.4))
        canvas.polyline([flat_big, flat_small, slope_small, slope_big, flat_big], width=0.4)
    else:
        canvas.polyline([
            _v2_add(big, _v2_scale(perp, half_big)),
            _v2_add(small, _v2_scale(perp, half_small)),
            _v2_add(small, _v2_scale(perp, -half_small)),
            _v2_add(big, _v2_scale(perp, -half_big)),
        ], width=0.4, close=True)


def _draw_cap(canvas: _Canvas, end: Vec2, axis_into_pipe: Vec2) -> None:
    perp = _v2_perp(axis_into_pipe)
    r = 1.5
    pts = []
    for step in range(9):
        theta = math.pi * step / 8
        along = -math.sin(theta) * r * 0.9
        across = math.cos(theta) * r
        pts.append(_v2_add(end, _v2_add(_v2_scale(perp, across),
                                        _v2_scale(axis_into_pipe, along))))
    canvas.polyline(pts, width=0.4)


def _draw_box_on_axis(canvas: _Canvas, e0: Vec2, e1: Vec2) -> None:
    axis = _v2_norm(_v2_sub(e1, e0))
    perp = _v2_perp(axis)
    half = max(_v2_len(_v2_sub(e1, e0)) * 0.35, 1.2)
    corners = [
        _v2_add(e0, _v2_scale(perp, half)),
        _v2_add(e1, _v2_scale(perp, half)),
        _v2_add(e1, _v2_scale(perp, -half)),
        _v2_add(e0, _v2_scale(perp, -half)),
    ]
    canvas.polyline(corners, width=0.35, close=True)


# ---------------------------------------------------------------------------
# Dimensions
#
# Dimensions are drawn with *isometric skew*: the extension (leader) bars and
# the dimension line always run along projected world-axis directions, so the
# whole callout lies on an isometric plane instead of being screen-
# perpendicular. Point pairs that are not axis-aligned get an *offset box*:
# a dashed rectangle (two axes differ) or cuboid (all three differ) whose
# axis-aligned legs are dimensioned individually, each on the side that
# collides least with geometry, labels, and earlier dimensions.

_AXIS_VECS: tuple[Vec3, ...] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
_DIM_FONT = 6.0
_DIM_CAP = _cap_height_mm(_DIM_FONT)


def _axis_screen_dirs(proj: Projector) -> tuple[Vec2, Vec2, Vec2]:
    """Screen-space unit direction of each world axis (+X, +Y, +Z).

    Constant for a given projector (orientation is fixed after init), so the
    result is cached on it -- this sits inside the per-candidate planning loop.
    """
    dirs = getattr(proj, "_axis_dirs_cache", None)
    if dirs is None:
        origin = proj.raw((0.0, 0.0, 0.0))
        dirs = tuple(_v2_norm(_v2_sub(proj.raw(v), origin)) for v in _AXIS_VECS)
        proj._axis_dirs_cache = dirs
    return dirs


def _segs_cross(a: Vec2, b: Vec2, c: Vec2, d: Vec2) -> bool:
    """Intersection test; shared endpoints do not count, but near-collinear
    overlap does (a dimension line lying along a parallel pipe run is a
    collision even though the segments never properly cross)."""
    def shrink(p: Vec2, q: Vec2) -> tuple[Vec2, Vec2]:
        return (_v2_add(p, _v2_scale(_v2_sub(q, p), 0.03)),
                _v2_add(q, _v2_scale(_v2_sub(p, q), 0.03)))

    def orient(p: Vec2, q: Vec2, r: Vec2) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    a, b = shrink(a, b)
    c, d = shrink(c, d)
    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    if o1 * o2 < 0 and o3 * o4 < 0:
        return True
    ab = _v2_sub(b, a)
    ab_len = _v2_len(ab)
    if ab_len < 1e-9:
        return False
    # |orient| / ab_len is the point-to-line distance: both endpoints of cd
    # within 0.3mm of ab's line means near-collinear; overlap iff cd's
    # projection onto ab intersects the (0, 1) parameter span.
    if abs(o1) < 0.3 * ab_len and abs(o2) < 0.3 * ab_len:
        t1 = ((c[0] - a[0]) * ab[0] + (c[1] - a[1]) * ab[1]) / (ab_len * ab_len)
        t2 = ((d[0] - a[0]) * ab[0] + (d[1] - a[1]) * ab[1]) / (ab_len * ab_len)
        lo, hi = min(t1, t2), max(t1, t2)
        return hi > 0.0 and lo < 1.0
    return False


def _seg_hits_box(p: Vec2, q: Vec2,
                  box: tuple[float, float, float, float]) -> bool:
    bx, by, bw, bh = box
    if (bx <= p[0] <= bx + bw and by <= p[1] <= by + bh) or \
       (bx <= q[0] <= bx + bw and by <= q[1] <= by + bh):
        return True
    corners = [(bx, by), (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)]
    return any(_segs_cross(p, q, c1, c2)
               for c1, c2 in zip(corners, corners[1:] + corners[:1]))


def _text_aabb(centre: Vec2, w: float, h: float,
               angle_deg: float) -> tuple[float, float, float, float]:
    theta = math.radians(angle_deg)
    ww = abs(w * math.cos(theta)) + abs(h * math.sin(theta))
    hh = abs(w * math.sin(theta)) + abs(h * math.cos(theta))
    return (centre[0] - ww / 2, centre[1] - hh / 2, ww, hh)


def _plan_dim_geometry(canvas: _Canvas, a: Vec2, b: Vec2, direction: Vec2,
                       offset_mm: float, text: str) -> dict:
    """Geometry for one dimension pushed off the measured segment along
    ``direction`` (a projected world-axis unit vector)."""
    off = _v2_scale(direction, offset_mm)
    da, db = _v2_add(a, off), _v2_add(b, off)
    gap, over = _v2_scale(direction, 0.8), _v2_scale(direction, 1.2)
    ext = [(_v2_add(a, gap), _v2_add(da, over)),
           (_v2_add(b, gap), _v2_add(db, over))]
    axis = _v2_norm(_v2_sub(db, da))
    angle = math.degrees(math.atan2(-(db[1] - da[1]), db[0] - da[0]))
    if angle > 90 or angle < -90:
        angle += 180
    label_pos = _v2_add(_v2_mid(da, db), _v2_scale(direction, 2.2))
    canvas.pdf.set_font("Helvetica", size=_DIM_FONT)
    tw = canvas.pdf.get_string_width(text)
    text_box = _text_aabb((label_pos[0], label_pos[1] - _DIM_CAP / 2),
                          tw, _DIM_CAP, angle)
    return {"da": da, "db": db, "axis": axis, "ext": ext, "angle": angle,
            "label_pos": label_pos, "text": text, "text_box": text_box,
            "direction": direction}


def _score_dim_geometry(canvas: _Canvas, geom: dict, away: Vec2) -> float:
    """Collision cost of a candidate placement (lower is better)."""
    score = 0.0
    for seg in canvas.segments:
        if _segs_cross(geom["da"], geom["db"], seg[0], seg[1]):
            score += 3.0
        if _seg_hits_box(seg[0], seg[1], geom["text_box"]):
            score += 2.0
        for e in geom["ext"]:
            if _segs_cross(e[0], e[1], seg[0], seg[1]):
                score += 1.0
    for box in canvas.label_boxes:
        if _boxes_overlap(geom["text_box"], box, 0.3):
            score += 5.0
    if canvas.bounds is not None:
        bx, by, bw, bh = canvas.bounds
        tx, ty, tw, th = geom["text_box"]
        if tx < bx or ty < by or tx + tw > bx + bw or ty + th > by + bh:
            score += 10.0
    # Everything else equal, push towards the open side of the sheet.
    score -= 0.5 * (geom["direction"][0] * away[0] + geom["direction"][1] * away[1])
    return score


def _plan_best_dim(canvas: _Canvas, proj: Projector, p3a: Vec3, p3b: Vec3,
                   text: str, offset_mm: float, span_axes: list[int],
                   draw_centre: Vec2) -> tuple[dict | None, float]:
    """Best-scoring placement for a dimension between two 3D points.

    Offset candidates are the world axes NOT spanned by the measured
    segment (both signs), so the leader bars and dimension line stay on an
    isometric plane. Falls back to the screen perpendicular only for fully
    skew segments (all three axes spanned, e.g. an overridden diagonal).
    """
    a, b = proj.page(p3a), proj.page(p3b)
    screen_axis = _v2_norm(_v2_sub(b, a))
    if screen_axis == (0.0, 0.0):
        return None, 0.0
    dirs = _axis_screen_dirs(proj)
    cands = [_v2_scale(dirs[i], sign)
             for i in range(3) if i not in span_axes
             for sign in (1.0, -1.0)]
    cands = [d for d in cands
             if abs(d[0] * screen_axis[0] + d[1] * screen_axis[1]) < 0.95]
    if not cands:
        perp = _v2_perp(screen_axis)
        cands = [perp, _v2_scale(perp, -1.0)]
    away = _v2_norm(_v2_sub(_v2_mid(a, b), draw_centre))
    best, best_score = None, 0.0
    for direction in cands:
        geom = _plan_dim_geometry(canvas, a, b, direction, offset_mm, text)
        score = _score_dim_geometry(canvas, geom, away)
        if best is None or score < best_score:
            best, best_score = geom, score
    return best, best_score


def _render_dim(canvas: _Canvas, geom: dict) -> None:
    for e in geom["ext"]:
        canvas.line(e[0], e[1], width=0.15, record=False)
    canvas.line(geom["da"], geom["db"], width=0.2)  # recorded: later dims avoid it
    _draw_arrowhead(canvas, geom["da"], geom["axis"])
    _draw_arrowhead(canvas, geom["db"], _v2_scale(geom["axis"], -1.0))
    canvas.text(geom["label_pos"], geom["text"], size=_DIM_FONT, angle=geom["angle"])
    canvas.label_boxes.append(geom["text_box"])


def _draw_dimension(canvas: _Canvas, proj: Projector, dim: Dimension,
                    units_coords: str, draw_centre: Vec2, min_leg: float) -> None:
    delta = tuple(t - f for f, t in zip(dim.p_from, dim.p_to))
    span_axes = [i for i in range(3) if abs(delta[i]) >= min_leg]
    # Magnitude only: the side is chosen by collision scoring, and an
    # explicit sidecar offset_mm of 0 (flush on the run) is honoured.
    offset_mm = abs(dim.offset_mm)
    if len(span_axes) >= 2 and not dim.text:
        _draw_offset_box(canvas, proj, dim, delta, span_axes,
                         units_coords, draw_centre, offset_mm)
        return
    # Axis-aligned (or overridden-text / sub-readable) segment: one dimension.
    geom, _ = _plan_best_dim(canvas, proj, dim.p_from, dim.p_to,
                             dim.computed_text(units_coords),
                             offset_mm, span_axes, draw_centre)
    if geom is not None:
        _render_dim(canvas, geom)


def _offset_box_corners(p_from: Vec3, delta: Vec3,
                        axes: list[int]) -> dict[frozenset, Vec3]:
    """Corners of the offset rectangle/cuboid, keyed by the set of axes
    already applied: 4 corners for two axes, 8 for three."""
    corners: dict[frozenset, Vec3] = {}
    for bits in range(1 << len(axes)):
        applied = frozenset(ax for n, ax in enumerate(axes) if bits >> n & 1)
        pt = list(p_from)
        for ax in applied:
            pt[ax] += delta[ax]
        corners[applied] = tuple(pt)
    return corners


def _offset_box_edges(corners: dict[frozenset, Vec3]) -> list[tuple[Vec3, Vec3]]:
    """Box edges connect corners whose applied-axis sets differ by one axis."""
    keys = list(corners)
    return [(corners[ka], corners[kb])
            for i, ka in enumerate(keys) for kb in keys[i + 1:]
            if len(ka ^ kb) == 1]


def _draw_offset_box(canvas: _Canvas, proj: Projector, dim: Dimension,
                     delta: Vec3, axes: list[int], units_coords: str,
                     draw_centre: Vec2, offset_mm: float) -> None:
    """Skew dimension: dashed offset rectangle (2 axes) or cuboid (3 axes),
    dimensioning each axis-aligned leg of the least-collision corner path."""
    corners = _offset_box_corners(dim.p_from, delta, axes)
    for e3a, e3b in _offset_box_edges(corners):
        a, b = proj.page(e3a), proj.page(e3b)
        if _v2_len(_v2_sub(b, a)) > 0.6:
            canvas.dashed(a, b, width=0.18, record=True)

    inch = coord_to_inch_factor(units_coords)

    best_order: tuple[int, ...] | None = None
    best_cost = 0.0
    for order in permutations(axes):
        cost, applied, prev = 0.0, frozenset(), dim.p_from
        for ax in order:
            nxt = corners[applied | {ax}]
            text = format_feet_inches(abs(delta[ax]) * inch)
            _, leg_score = _plan_best_dim(canvas, proj, prev, nxt, text,
                                          offset_mm, [ax], draw_centre)
            cost += leg_score
            applied, prev = applied | {ax}, nxt
        if best_order is None or cost < best_cost:
            best_order, best_cost = order, cost

    # Draw the winning path leg by leg, re-picking each leg's side so a leg
    # also avoids the legs already drawn before it.
    applied, prev = frozenset(), dim.p_from
    for ax in best_order or ():
        nxt = corners[applied | {ax}]
        text = format_feet_inches(abs(delta[ax]) * inch)
        geom, _ = _plan_best_dim(canvas, proj, prev, nxt, text,
                                 offset_mm, [ax], draw_centre)
        if geom is not None:
            _render_dim(canvas, geom)
        applied, prev = applied | {ax}, nxt


def _draw_arrowhead(canvas: _Canvas, tip: Vec2, direction: Vec2) -> None:
    perp = _v2_perp(direction)
    base = _v2_add(tip, _v2_scale(direction, 1.4))
    canvas.polyline([
        _v2_add(base, _v2_scale(perp, 0.45)), tip, _v2_add(base, _v2_scale(perp, -0.45)),
    ], width=0.2, record=False)


# ---------------------------------------------------------------------------
# BOM / tables / furniture


def _bom_key(comp: Component) -> tuple:
    return (classify(comp.type), comp.item_code or "?",
            (comp.description or "").strip().lower())


def _build_bom(doc: PcfDocument, comps: list[tuple[Component, str]]) -> dict:
    inch_factor = coord_to_inch_factor(doc.units_coords)
    materials = doc.materials_descriptions()
    rows: dict[tuple, dict] = {}
    order = 0
    for idx, (comp, _ref) in enumerate(comps):
        cls = classify(comp.type)
        if cls in ("CONNECTION", "MESSAGE", "GAP"):
            continue
        desc = (comp.description or "").lower()
        if cls == "COUPLING" and "weld" in desc:
            continue  # welds are counted in the weld table, not the BOM
        key = _bom_key(comp)
        row = rows.get(key)
        if row is None:
            bore = comp.bore
            nps = format_nps(bore_to_nps(bore, doc.units_bore)) if bore else ""
            description = comp.description or materials.get(comp.item_code or "", "") \
                or comp.type
            row = rows[key] = {
                "order": order, "item": comp.item_code or "?",
                "description": description, "nps": nps, "class": cls,
                "qty": 0, "length_in": 0.0, "weight": 0.0,
                "_callout_ids": set(), "_ucis": set(),
            }
            order += 1
        row["qty"] += 1
        row["_callout_ids"].add(idx)
        if comp.uci:
            row["_ucis"].add(comp.uci)
        if comp.weight:
            row["weight"] += comp.weight
        if cls == "PIPE":
            eps = comp.end_points
            if len(eps) >= 2:
                row["length_in"] += eps[0].distance_to(eps[1]) * inch_factor
    return rows


_CALLOUT_FONT = 6.0
_CALLOUT_CAP = _cap_height_mm(_CALLOUT_FONT)


def _draw_callouts(canvas: _Canvas, proj: Projector, comps, anchors, bom_rows,
                   pipe_labels: dict[int, str], draw_centre) -> list[Callout]:
    """Draw component callouts.

    Pipe pieces are labelled in place with their cut-list name (e.g. "2A"),
    adjacent to the run and with no leader. Every other material item gets a
    tight square item-number box with a leader, one per BOM row (drawn at the
    first instance). Pipe labels are placed first so the leadered material
    boxes route around them.
    """
    callouts: list[Callout] = []

    # -- pass 1: in-place pipe labels (fixed to geometry, no leader) --------
    for idx, (comp, _ref) in enumerate(comps):
        if idx not in anchors or classify(comp.type) != "PIPE":
            continue
        label = pipe_labels.get(idx)
        if not label:
            continue
        anchor = anchors[idx]
        eps = [proj.page(p.xyz) for p in comp.end_points]
        if len(eps) >= 2:
            perp = _v2_perp(_v2_norm(_v2_sub(eps[1], eps[0])))
        else:
            perp = _v2_norm(_v2_sub(anchor, draw_centre)) or (0.0, -1.0)
        towards = _v2_sub(anchor, draw_centre)
        side = 1.0 if (towards[0] * perp[0] + towards[1] * perp[1]) >= 0 else -1.0
        canvas.pdf.set_font("Helvetica", size=_CALLOUT_FONT)
        tw = canvas.pdf.get_string_width(label)
        pos = _v2_add(anchor, _v2_scale(perp, side * 2.8))
        pos = canvas._clamp(pos, tw, _CALLOUT_CAP)
        canvas.label_boxes.append(
            (pos[0] - tw / 2, pos[1] - _CALLOUT_CAP / 2, tw, _CALLOUT_CAP))
        canvas.text((pos[0], pos[1] + _CALLOUT_CAP / 2), label, size=_CALLOUT_FONT)
        callouts.append(Callout(
            item=label, kind="pipe", x_mm=round(pos[0], 2), y_mm=round(pos[1], 2),
            anchor_x_mm=round(anchor[0], 2), anchor_y_mm=round(anchor[1], 2),
            leadered=False))

    # -- pass 2: square leadered material callouts, one per BOM row ---------
    done: set[tuple] = set()
    for idx, (comp, _ref) in enumerate(comps):
        if idx not in anchors or classify(comp.type) == "PIPE":
            continue
        key = _bom_key(comp)
        row = bom_rows.get(key)
        if row is None or key in done:
            continue
        done.add(key)
        anchor = anchors[idx]
        label = str(row["item"])
        canvas.pdf.set_font("Helvetica", size=_CALLOUT_FONT)
        tw = canvas.pdf.get_string_width(label)
        pad = 0.6  # very tight padding around the number
        side_len = max(tw, _CALLOUT_CAP) + 2 * pad
        pos = canvas.place_label(anchor, side_len, side_len, draw_centre, min_leader=6.0)
        canvas.line(anchor, pos, width=0.12)
        with canvas.pdf.local_context():
            canvas.pdf.set_fill_color(255, 255, 255)
            canvas.pdf.set_line_width(0.3)
            canvas.pdf.rect(pos[0] - side_len / 2, pos[1] - side_len / 2,
                            side_len, side_len, style="DF")
        canvas.text((pos[0], pos[1] + _CALLOUT_CAP / 2), label, size=_CALLOUT_FONT)
        callouts.append(Callout(
            item=label, kind="material", x_mm=round(pos[0], 2), y_mm=round(pos[1], 2),
            anchor_x_mm=round(anchor[0], 2), anchor_y_mm=round(anchor[1], 2),
            leadered=True))

    return callouts


def _draw_notes(canvas: _Canvas, notes: list[str], region: tuple) -> None:
    """Numbered NOTES block, top-left of the drawing region (under the north
    arrow). Its box is registered so dimensions and callouts route around it."""
    rx, ry, _rw, _rh = region
    x, y = rx + 2.0, ry + 22.0
    pdf = canvas.pdf
    pdf.set_font("Helvetica", style="B", size=6.5)
    pdf.text(x, y, "NOTES:")
    width = pdf.get_string_width("NOTES:")
    line_h = 3.0
    pdf.set_font("Helvetica", size=6.0)
    for n, note in enumerate(notes, start=1):
        text = f"{n}. {note}"[:70]
        pdf.text(x, y + n * line_h, text)
        width = max(width, pdf.get_string_width(text))
    canvas.label_boxes.append(
        (x - 1.0, y - 2.6, width + 2.0, line_h * len(notes) + 3.6))


def _draw_nts_stamp(canvas: _Canvas, region: tuple) -> None:
    """Bold NOT TO SCALE stamp, bottom-left of the drawing area. Its box is
    registered so callouts and dimensions route around it."""
    rx, ry, _rw, rh = region
    pdf = canvas.pdf
    text = "NOT TO SCALE"
    pdf.set_font("Helvetica", style="B", size=8.5)
    width = pdf.get_string_width(text)
    x, y = rx + 2.0, ry + rh - 2.5
    pdf.text(x, y, text)
    canvas.label_boxes.append((x - 1.0, y - 4.0, width + 2.0, 5.5))


def _draw_overflow_warning(canvas: _Canvas, draw_region: tuple, which: str) -> None:
    """Loud banner: a table was cut off, so the sheet must be split."""
    pdf = canvas.pdf
    rx, ry, rw, rh = draw_region
    text = f"{which} CUT OFF - SPLIT THIS SHEET"
    box_w, box_h = 100.0, 8.5
    bx = rx + (rw - box_w) / 2
    by = ry + 1.5
    with pdf.local_context():
        pdf.set_fill_color(214, 40, 40)
        pdf.set_draw_color(150, 0, 0)
        pdf.set_line_width(0.7)
        pdf.rect(bx, by, box_w, box_h, style="DF")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", style="B", size=10.0)
        tw = pdf.get_string_width(text)
        pdf.text(bx + (box_w - tw) / 2, by + box_h / 2 + 1.6, text)


def _draw_border(canvas: _Canvas, page_w: float, page_h: float, border: float) -> None:
    pdf = canvas.pdf
    pdf.set_line_width(0.7)
    pdf.rect(border, border, page_w - 2 * border, page_h - 2 * border)
    pdf.set_line_width(0.25)
    pdf.rect(border - 1.6, border - 1.6, page_w - 2 * border + 3.2,
             page_h - 2 * border + 3.2)


def _draw_north_arrow(canvas: _Canvas, proj: Projector, at: Vec2) -> None:
    angle = math.radians(proj.north_arrow_angle())
    tip = (at[0] + 6.0 * math.cos(angle), at[1] - 6.0 * math.sin(angle))
    canvas.line(at, tip, width=0.4)
    direction = _v2_norm(_v2_sub(tip, at))
    _draw_arrowhead(canvas, tip, _v2_scale(direction, -1.0))
    canvas.text((tip[0] + direction[0] * 3, tip[1] + direction[1] * 3 + 1.0), "N", size=8.0)


def _draw_bom_panel(canvas: _Canvas, bom_rows: dict, cut_pieces: list[CutPiece],
                    welds: list[Weld], doc: PcfDocument,
                    x: float, y: float, w: float, h: float,
                    show_cut_table: bool) -> tuple[bool, bool]:
    """Draw the BOM/cut-list panel; return (bom_truncated, cut_truncated)."""
    bom_truncated = False
    cut_truncated = False
    pdf = canvas.pdf
    pdf.set_line_width(0.3)
    pdf.line(x, y, x, y + h)

    cursor = y + 4
    canvas.text((x + w / 2, cursor), "BILL OF MATERIALS", size=7.5)
    cursor += 2.0

    col_item = x + 1.5
    col_desc = x + 9
    col_nps = x + w - 22
    col_qty = x + w - 9

    pdf.set_font("Helvetica", size=5.5)
    pdf.text(col_item, cursor + 2.4, "PC")
    pdf.text(col_desc, cursor + 2.4, "DESCRIPTION")
    pdf.text(col_nps, cursor + 2.4, "NPS")
    pdf.text(col_qty, cursor + 2.4, "QTY")
    cursor += 3.4
    pdf.line(x, cursor, x + w, cursor)

    rows = sorted(bom_rows.values(), key=lambda r: _item_sort_key(r["item"]))
    max_desc_chars = max(int((col_nps - col_desc) / 1.55), 8)
    for row in rows:
        if cursor > y + h - (30 if show_cut_table else 8):
            pdf.text(col_item, cursor + 2.6, "...")
            cursor += 3.0
            bom_truncated = True
            break
        qty = (format_feet_inches(row["length_in"]) if row["class"] == "PIPE"
               else str(row["qty"]))
        desc = row["description"][:max_desc_chars]
        pdf.set_font("Helvetica", size=5.5)
        pdf.text(col_item, cursor + 2.6, str(row["item"]))
        pdf.text(col_desc, cursor + 2.6, desc)
        pdf.text(col_nps, cursor + 2.6, row["nps"])
        pdf.text(col_qty, cursor + 2.6, qty)
        cursor += 3.0

    if show_cut_table and cut_pieces:
        cursor += 3.0
        canvas.text((x + w / 2, cursor + 2), "CUT LIST", size=7.0)
        cursor += 4.0
        pdf.set_font("Helvetica", size=5.5)
        pdf.text(col_item, cursor + 2.4, "CUT")
        pdf.text(col_desc, cursor + 2.4, "NPS")
        pdf.text(col_nps, cursor + 2.4, "LENGTH")
        cursor += 3.2
        pdf.line(x, cursor, x + w, cursor)
        for piece in sorted(cut_pieces, key=lambda p: -p.cut_length):
            if cursor > y + h - 12:
                pdf.text(col_item, cursor + 2.6, "...")
                cursor += 3.0
                cut_truncated = True
                break
            pdf.text(col_item, cursor + 2.6, piece.label)
            pdf.text(col_desc, cursor + 2.6, piece.nps)
            pdf.text(col_nps, cursor + 2.6, piece.cut_length_text(doc.units_coords))
            cursor += 3.0

    # Weld summary at panel bottom.
    counts: dict[str, int] = {}
    for weld in welds:
        counts[weld.label] = counts.get(weld.label, 0) + 1
    if counts:
        summary = "  ".join(f"{label}: {n}" for label, n in sorted(counts.items()))
        canvas.text((x + w / 2, y + h - 2.0), f"WELDS - {summary}", size=6.0)

    return bom_truncated, cut_truncated


def _item_sort_key(item: str):
    try:
        return (0, int(item), item)
    except (TypeError, ValueError):
        return (1, 0, str(item))


def _draw_title_block(canvas: _Canvas, doc: PcfDocument, options: RenderOptions,
                      x: float, y: float, w: float, h: float) -> None:
    pdf = canvas.pdf
    pdf.set_line_width(0.4)
    pdf.line(x, y, x + w, y)

    logo_w = w * 0.18
    fields_x = x + logo_w + 2

    if options.logo_path and Path(options.logo_path).is_file():
        try:
            pdf.image(options.logo_path, x + 2, y + 2, w=logo_w - 4, h=h - 4,
                      keep_aspect_ratio=True)
        except Exception:
            canvas.text((x + logo_w / 2, y + h / 2), "LOGO", size=8)
    elif options.company_lines:
        for n, line in enumerate(options.company_lines[:4]):
            canvas.text((x + logo_w / 2, y + 5 + n * 4), line, size=6.5)
    pdf.line(x + logo_w, y, x + logo_w, y + h)

    pipeline_refs = ", ".join(p.reference for p in doc.pipelines[:3])
    if len(doc.pipelines) > 3:
        pipeline_refs += f" (+{len(doc.pipelines) - 3})"

    printed_date = options.date or _date.today().isoformat()
    fields = [
        ("PROJECT", options.project), ("JOB", options.job),
        ("LINE", pipeline_refs),
        ("DRAWING NO.", options.drawing_no or (Path(doc.source_path).stem
                                               if doc.source_path else "")),
        ("DATE", printed_date), ("REV", options.revision),
    ]
    # Split the width right of the logo between the two field columns and the
    # optional DRAWING PROPERTIES / REQUIREMENTS list columns.
    avail_w = w - logo_w - 4
    n_lists = (1 if options.properties else 0) + (1 if options.requirements else 0)
    fields_frac = {0: 1.0, 1: 0.64, 2: 0.5}[n_lists]
    col_w = avail_w * fields_frac / 2
    list_w = (avail_w * (1 - fields_frac) / n_lists) if n_lists else 0.0
    for n, (label, value) in enumerate(fields):
        col = n % 2
        row = n // 2
        fx = fields_x + col * col_w
        fy = y + 4 + row * (h - 6) / 3
        pdf.set_font("Helvetica", size=5.0)
        pdf.text(fx, fy, label)
        pdf.set_font("Helvetica", size=6.5)
        pdf.text(fx, fy + 3.0, str(value)[:52])

    # Drawing properties and requirements / quality notes on the right end.
    list_x = fields_x + 2 * col_w + 4
    if options.properties:
        _draw_title_list(pdf, list_x, y, h, "DRAWING PROPERTIES",
                         [f"{k}: {v}" for k, v in options.properties.items()])
        list_x += list_w
    if options.requirements:
        _draw_title_list(pdf, list_x, y, h, "REQUIREMENTS", options.requirements)

    if options.not_to_scale:
        canvas.text((x + w - 18, y + h - 2.0), "NOT TO SCALE", size=5.5)


def _draw_title_list(pdf, x: float, y: float, h: float, heading: str,
                     lines: list[str]) -> None:
    """One headed list column in the title block (properties, requirements)."""
    pdf.line(x - 2, y, x - 2, y + h)
    pdf.set_font("Helvetica", size=5.0)
    pdf.text(x, y + 4, heading)
    pdf.set_font("Helvetica", size=5.2)
    for n, line in enumerate(lines[:6]):
        pdf.text(x, y + 7.5 + n * 3.0, str(line)[:60])
