"""Rules-based single-line isometric PDF rendering with weld capture.

Projection: true isometric. After the plan is oriented (north axis + view
quadrant), East contributes (+cos30, +sin30), North (+cos30, -sin30), and
Up (0, -1) in page space (y grows downward, matching PDF coordinates), so
elevation always draws straight up and both plan axes draw at 30 degrees.
A sheet carrying piping that is flat to the ground on a 45/135/225/315
bearing gets one departure from that: such a run projects dead vertical,
the way a riser reads, so a plan shear tilts it ~10 degrees off vertical
(RenderOptions.skew_deg). Risers stay vertical; see set_skew().

Symbols are dispatched per component class using the conventions proven in
the wmdb renderers: pipes are single lines, elbows turn at their
centre-point corner, valves are bow-ties with subtype decorations, reducers
are trapezoids (eccentric ones keep their FLAT-DIRECTION side flat), olets
branch off the header centreline. Flanges draw one long bar at the gasket
face -- the flanged end, not the welded one -- skewed onto an isometric
plane like the dimension callouts and about twice a dimension offset long,
so a flanged connection is unmistakable on a full sheet.

Welds are drawn as small filled dots only -- their numbered balloons live
in the weld-tracking system as a separate overlay layer, not on the sheet.
Every weld's page x/y (mm, top-left origin) is still captured during the
same layout pass that draws the dot, so the weld-map upload keeps working;
positions are never re-measured from the PDF.

Component callouts are one style for everything the shop has to identify:
a square box carrying the item number (materials) or the cut-list name
(pipe pieces), standing off the centreline with a leader to the component.
If the BOM or cut-list table overflows the sheet a loud "SPLIT SHEET"
warning is drawn and reported.

Continuation callouts mark every point where the piping leaves the sheet:
an arrow along the run plus a block naming the **next rendered drawing**
and the hand-off point's plant coordinates. The drawing name is resolved
across the set of sheets being rendered together (see continuations.py) --
never taken from the file's own spool/pipeline reference, which names the
neighbouring piping rather than the neighbouring sheet.

Dimensional callouts have isometric skew: leader bars, dimension lines and
the *text itself* run along projected world axes, so the whole callout --
glyphs included -- lies on the isometric plane its goalposts define. Point
pairs that are not axis-aligned are decomposed into a dashed offset
rectangle (one plane) or cuboid (three axes) whose legs are dimensioned
individually on the least-colliding side. Whether a leg counts is decided
in page millimetres rather than as a fraction of the model, so a small roll
in a long line still gets its box. Three standard text placements are used
according to how much room the dimension has: text breaking the dimension
line, text leadered off a full-length line, or -- when the span is too
short even for the arrows -- arrows outside the goalposts with leadered
text. See _plan_dim_geometry().
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date as _date
from itertools import permutations
from pathlib import Path
from typing import Any

from . import geometry
from .continuations import Continuation
from .cutlist import CutPiece, build_cutlist, pulled_bend_arc_length
from .dims import (DEFAULT_OFFSET_MM, Dimension, _welded_end_index, flange_face,
                   infer_dimensions, load_sidecar, merge_with_sidecar)
from .flow import FlowArrow, derive_flow_arrows
from .jacket import (draw_jacket_underlay, jacket_olet_dimensions,
                     load_jacket_document)
from .model import Component, PcfDocument, Point
from .skeys import (classify, filter_symbol, is_annotation_symbol, is_blind_flange,
                    is_instrument_valve, is_pulled_bend, is_slip_on_flange, is_weld_coupling,
                    looks_like_flange, valve_operator, valve_subtype)
from .themes import (BOLTED_SUPPORT_BOM_DESCS, BOLTED_SUPPORT_STYLES,
                     BOM_SIDES, FONT_STYLES, INK_COLORS, SHEET_THEMES,
                     SW_STYLES, TIEIN_FLANGE_STYLES, WELD_MARK_STYLES,
                     WELDED_SUPPORT_BOM_DESCS, WELDED_SUPPORT_STYLES,
                     _rng_for, apply_spool_viewport, configure_pdf_font_style,
                     draw_bolted_supports, draw_cad_clutter, draw_cad_redlines,
                     draw_cyan_iso_pad_background, draw_dashed_continuations,
                     draw_detail_inset, draw_flow_arrows,
                     draw_hand_x_weld_symbol, draw_hard_distractors,
                     draw_insulation_envelope, draw_offset_triangles,
                     draw_pipe_item_boxes, draw_pipe_support_symbols,
                     draw_stacked_dim_chains, draw_styled_sw_symbol,
                     draw_styled_tiein_flange, draw_styled_weld_symbol,
                     draw_themed_bom_panel, draw_themed_border,
                     draw_themed_north_arrow, draw_themed_title_block,
                     draw_tiein_flange_annotations, draw_weld_root_gap,
                     draw_welded_supports, ink_rgb,
                     select_mixed_stroke_redline, theme_layout_regions)
from .units import bore_to_nps, coord_to_inch_factor, format_feet_inches, format_nps
from .welds import (GAP_COUPLING_MAX_INCHES, Weld, component_spools,
                    derive_welds)

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]

_COS30 = math.cos(math.radians(30))
_SIN30 = math.sin(math.radians(30))

_PAPERS = {
    "tabloid": (431.8, 279.4),   # 11x17 - the industry standard iso sheet
    "tabloid-portrait": (279.4, 431.8),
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
    # Page length (mm) of the bar drawn across the gasket face of a flange.
    # Twice the standard dimension offset by default, which is what makes a
    # flanged connection read at a glance on a full sheet.
    flange_bar_mm: float = 2 * DEFAULT_OFFSET_MM
    show_bom: bool = True
    show_cut_table: bool = True
    detect_ffw: bool = False
    dims_sidecar: str | None = None  # read overrides from here when set
    # Callout crowding: 1.0 = default spacing, 1.35 = one "spread out" step,
    # 0.74 = one "pack closer" step. Clamped to [0.4, 3.0] at render time.
    # Controls the leadered material (item-number) callouts; weld dots and
    # in-place pipe labels are fixed to geometry and never move.
    balloon_spread: float = 1.0
    # Balloon every instance of a material item, not just the first one on the
    # sheet. A fabrication isometric has to let a fitter identify each fitting
    # in front of them, so six elbows off one BOM row need six item-number
    # boxes. Set False for the older one-balloon-per-BOM-row behaviour, which
    # gives a much quieter page at the cost of leaving fittings unidentified.
    balloon_every_instance: bool = True
    # Schematic (not-to-scale) drawing: pipe/nipple runs are compressed or
    # stretched toward the nts_min_mm / nts_max_mm target range
    # on the page, and the sheet is stamped NOT TO SCALE. This warps ONLY the
    # picture -- cut lengths, BOM totals, and dimension text are computed from
    # the true 3D model and never change.
    not_to_scale: bool = True
    nts_min_mm: float = 8.0
    nts_max_mm: float = 70.0
    # Visual skew (degrees) applied to piping that is flat to the ground but
    # runs on a 45/135/225/315-degree bearing: in a true isometric such a run
    # draws as a dead vertical line, on top of how risers and downcomers
    # read. The skew tilts it off vertical so the two cannot be confused. It
    # is applied only to sheets that contain such a run, and like the
    # not-to-scale warp it changes the picture only. 0 disables it.
    skew_deg: float = 10.0
    # Hybrid (distance-split) mode: the grouping attribute whose values are
    # the spools on this sheet (e.g. SPOOL-IDENTIFIER). When set, each spool
    # region is labelled on the drawing and every weld joining two different
    # spools is declared a field weld: "F.W." tag at the dot, label FW, and
    # "Field Weld" in the welds CSV notes column.
    spool_key: str | None = None
    # Where the piping leaves this sheet, and for which drawing. Resolved by
    # continuations.build_continuation_map() over every document about to be
    # rendered together, because the answer is the name of the NEXT SHEET --
    # not the neighbouring spool, which is all the PCF itself knows. Empty
    # means the sheet was rendered without knowledge of its neighbours, and
    # only the file's own END-CONNECTION references (if any) are available.
    continuations: list[Continuation] = field(default_factory=list)
    show_weld_summary: bool = True  # printed panel total only
    group_cuts_by_length: bool = False
    line_weight_scale: float = 1.0
    dimension_font_scale: float = 1.0
    dimension_style: str = "auto"  # auto | leader
    # Field-fit & socket-weld fabrication options (v0.3.1)
    ffw_as_shop: bool = False
    ffw_allow_in: float = 0.0
    sw_pullback_in: float = 0.0
    jacket_path: str | None = None
    # Title-block revision metadata
    rev_desc: str = ""
    rev_rows: list[str] = field(default_factory=list)
    # Opt-in styling themes & annotation flags (default = classic unchanged UX)
    sheet_theme: str = "classic"     # classic | isogen | refinery_ta | euro_grid | simplified_redliner | hand_drawn_grid
    bom_side: str = "right"          # right | left
    ink_color: str = "black"         # black | red | crimson
    color_cad_layers: bool = False   # red piping + teal dims + black BOM/annotations
    weld_mark_style: str = "default" # default | small_dot | tick | square | x_mark
    add_clutter: bool = False        # realistic hanger/support/continuation callouts
    add_pipe_supports: bool = False  # non-weld hanger/shoe/guide/anchor symbols ON straight runs
    add_flow_arrows: bool = False    # non-weld solid-black inline flow-direction arrows on pipe runs
    add_continuations: bool = False  # non-weld dashed continuation stubs + elbows + break squiggles
    add_insulation: bool = False     # parallel dashed insulation envelope lines straddling pipe runs
    add_offset_triangles: bool = False  # solid diagonally hatched 45-deg offset triangles (non-weld)
    heavy_dim_arrows: bool = False   # solid filled dim arrowheads + offset stacked dimension chains
    blank_bom: bool = False          # render empty/blank BOM table (web-redliner style)
    add_distractors: bool = False    # 2D structural detail, inline legend, highlighter, stamp
    add_redlines: bool = False       # optional engineering RFI redline callouts
    spool_scale: float = 1.0         # viewport zoom (0.50-1.05; 1.0 = default)
    spool_offset_x: float = 0.0      # viewport shift (-0.25..0.25)
    spool_offset_y: float = 0.0      # viewport shift (-0.25..0.25)
    # Benchmark / training-only visual simulation flags (do not enable on
    # production shop drawings).
    show_iso_grid: bool = False
    hide_weld_symbols: bool = False
    degrade_no_weld_dots: bool = False  # hides BOTH BW dots AND SW ticks/brackets
    add_weld_gaps: bool = False      # explicit 1/8" / 3/32" / 3mm butt-weld root gap breaks
    sw_style: str = "classic"        # classic | isogen_cup | ticks | dotless
    tiein_flange_style: str = "default"  # default | thin_bar_dotless | mustang_bolted
    thin_pipe: bool = False          # thinner CAD line width (~0.25-0.32 mm) on main pipe strokes
    font_style: str = "helvetica"    # helvetica | shx_cad | hand_draft | condensed
    # V9 realism simulation flags (opt-in only; all default off / "none")
    hand_x_welds: bool = False
    add_pipe_item_boxes: bool = False
    add_detail_inset: bool = False
    mixed_stroke_redline: bool = False
    welded_supports: str = "none"    # none | pipe_shoe | welded_shoe | trunnion
    bolted_supports: str = "none"    # none | bolt_shoe | ubolt | clamp | guide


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
    spool: str = ""      # spool value ("SP-1"; "SP-1 / SP-2" at a boundary)
    notes: str = ""      # "Field Weld" for inter-spool joints (hybrid mode)
    schedule: str = ""   # pipe schedule / wall (e.g. STD, SCH 80) when known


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


DISTRACTOR_KINDS: tuple[str, ...] = (
    "flow_arrow",
    "pipe_support",
    "valve_center",
    "inline_tag",
    "scope_line",
    "dim_arrow",
    "straight_pipe_mid",
    "bare_continuation",
)
# Additional distractor kinds emitted strictly by opt-in V9 simulation flags.
OPT_IN_DISTRACTOR_KINDS: tuple[str, ...] = (
    "pipe_item_box",
    "detail_inset",
)
_ALL_DISTRACTOR_KINDS: frozenset[str] = frozenset(DISTRACTOR_KINDS + OPT_IN_DISTRACTOR_KINDS)


@dataclass
class DistractorPoint:
    kind: str        # one of DISTRACTOR_KINDS
    x_mm: float      # page mm (top-left origin, y down) -- matches WeldPosition.x_mm
    y_mm: float      # page mm (top-left origin, y down) -- matches WeldPosition.y_mm
    x: float         # width-normalized 1000-unit canvas coord: x_mm * 1000 / page_width_mm
    y: float         # width-normalized 1000-unit canvas coord: y_mm * 1000 / page_width_mm
    subtype: str = ""  # optional context (e.g. twin_bar, bold_inline, BALL, material)


@dataclass
class FlangeTieIn:
    weld_number: int
    x_mm: float      # page mm (top-left origin, y down)
    y_mm: float      # page mm (top-left origin, y down)
    x: float         # width-normalized 1000-unit canvas coord
    y: float         # width-normalized 1000-unit canvas coord
    joint: str = ""
    label: str = ""
    nps: str = ""
    reason: str = ""  # open_flange_boundary | continuation_flange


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
    continuations: list[Continuation] = field(default_factory=list)
    flow_arrows: list[FlowArrow] = field(default_factory=list)
    distractors: list[DistractorPoint] = field(default_factory=list)
    flange_tieins: list[FlangeTieIn] = field(default_factory=list)
    bom_truncated: bool = False
    cut_truncated: bool = False
    warnings: list[str] = field(default_factory=list)
    drawing_cut_labels: dict[int, str] | None = None


_SCHEDULE_RE = re.compile(
    r"\b(?:SCH(?:EDULE)?[\s.-]*(\d+S?|STD|XS|XXS)|(STD|XS|XXS))\b",
    re.IGNORECASE,
)


def _extract_schedule_from_text(text: str | None) -> str:
    if not text:
        return ""
    m = _SCHEDULE_RE.search(text)
    if not m:
        return ""
    if m.group(1):
        val = m.group(1).upper()
        return val if val in ("STD", "XS", "XXS") else f"SCH {val}"
    return (m.group(2) or "").upper()


def _extract_doc_schedule(
    doc: PcfDocument | None,
    options: RenderOptions | None,
) -> str:
    if options and options.properties:
        for k, v in options.properties.items():
            if k.strip().upper() in ("SCHEDULE", "SCH", "WALL", "WALL THICKNESS"):
                val = str(v).strip()
                if val:
                    return val
    if doc is not None:
        for pipe in doc.pipelines:
            val = pipe.get("SCHEDULE")
            if val and val.strip():
                return val.strip()
        for mat_desc in doc.materials_descriptions().values():
            sch = _extract_schedule_from_text(mat_desc)
            if sch:
                return sch
    return ""


def _extract_component_schedule(
    comp: Component,
    doc: PcfDocument,
    materials: dict[str, str],
    options: RenderOptions,
) -> str:
    for attr in ("SCHEDULE", "WALL-THICKNESS"):
        raw = comp.get(attr)
        if raw and raw.strip():
            return raw.strip()
    for text in (
        comp.description,
        materials.get(comp.item_code or ""),
        materials.get(comp.get("MATERIAL-IDENTIFIER") or ""),
    ):
        sch = _extract_schedule_from_text(text)
        if sch:
            return sch
    return _extract_doc_schedule(doc, options)


def _weld_shop_or_field(label: str) -> str:
    return "field" if str(label or "").strip().upper() in ("FW", "FFW") else "shop"


def build_welds_payload(
    result: RenderResult,
    doc: PcfDocument | None = None,
    options: RenderOptions | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable ground-truth welds payload in width-normalized
    1000-unit canvas coordinates plus exact page mm coordinates.
    """
    norm_scale = 1000.0 / float(result.page_width_mm) if result.page_width_mm > 0 else 1.0
    fallback_sch = _extract_doc_schedule(doc, options)
    welds_out = []
    for w in result.welds:
        sch = (
            w.schedule
            or _extract_schedule_from_text(w.neighbors)
            or _extract_schedule_from_text(w.description)
            or fallback_sch
        )
        welds_out.append({
            "weld_number": w.number,
            "id": f"W{w.number:02d}",
            "x": round(w.x_mm * norm_scale, 2),
            "y": round(w.y_mm * norm_scale, 2),
            "x_mm": w.x_mm,
            "y_mm": w.y_mm,
            "label": w.label,
            "shop_or_field": _weld_shop_or_field(w.label),
            "joint": w.joint or "",
            "joint_type": w.joint or "",
            "nps": w.nps,
            "schedule": sch,
            "world_x": w.world_x,
            "world_y": w.world_y,
            "world_z": w.world_z,
            "pipeline": w.pipeline,
            "description": w.description or "",
            "neighbors": w.neighbors,
            "uci": w.uci,
            "spool": w.spool,
            "notes": w.notes,
        })
    return {
        "schema_version": "pcf2iso-welds-v1",
        "coord_system": "width_normalized_1000",
        "norm_width": 1000.0,
        "page_width_mm": result.page_width_mm,
        "page_height_mm": result.page_height_mm,
        "welds": welds_out,
    }


def write_welds_json(
    result: RenderResult,
    path: str | Path,
    *,
    doc: PcfDocument | None = None,
    options: RenderOptions | None = None,
) -> Path:
    """Serialize ``build_welds_payload(result, doc, options)`` to disk as JSON."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_welds_payload(result, doc, options), indent=2), encoding="utf-8")
    return out


def build_distractors_payload(result: RenderResult) -> dict[str, Any]:
    """Build a JSON-serializable sidecar payload of welds, distractors, and
    tie-in flange welds in width-normalized 1000-unit canvas coordinates
    (plus exact page mm coordinates for downstream scan-degradation pipelines).
    """
    norm_scale = 1000.0 / float(result.page_width_mm) if result.page_width_mm > 0 else 1.0
    welds_out = [
        {
            "weld_number": w.number,
            "id": f"W{w.number:02d}",
            "x": round(w.x_mm * norm_scale, 2),
            "y": round(w.y_mm * norm_scale, 2),
            "x_mm": w.x_mm,
            "y_mm": w.y_mm,
            "label": w.label,
            "shop_or_field": _weld_shop_or_field(w.label),
            "joint": w.joint or "",
            "joint_type": w.joint or "",
            "nps": w.nps,
            "schedule": w.schedule,
            "neighbors": w.neighbors,
        }
        for w in result.welds
    ]
    distractors_out = [
        {
            "kind": d.kind,
            "subtype": d.subtype,
            "x": d.x,
            "y": d.y,
            "x_mm": d.x_mm,
            "y_mm": d.y_mm,
        }
        for d in result.distractors
    ]
    tieins_out = [
        {
            "weld_number": t.weld_number,
            "id": f"W{t.weld_number:02d}",
            "x": t.x,
            "y": t.y,
            "x_mm": t.x_mm,
            "y_mm": t.y_mm,
            "joint": t.joint,
            "label": t.label,
            "nps": t.nps,
            "reason": t.reason,
        }
        for t in result.flange_tieins
    ]
    return {
        "schema_version": "pcf2iso-distractors-v1",
        "coord_system": "width_normalized_1000",
        "norm_width": 1000.0,
        "page_width_mm": result.page_width_mm,
        "page_height_mm": result.page_height_mm,
        "welds": welds_out,
        "distractors": distractors_out,
        "flange_tieins": tieins_out,
    }


def write_distractors_json(result: RenderResult, path: str | Path) -> Path:
    """Serialize ``build_distractors_payload(result)`` to disk as JSON."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_distractors_payload(result), indent=2), encoding="utf-8")
    return out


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
        # Plan shear that tilts the flat 45-degree run off vertical; see
        # set_skew(). 0.0 = pure isometric.
        self.skew = 0.0
        # Page transform, set by fit():
        self.scale = 1.0
        self.offset = (0.0, 0.0)

    def set_skew(self, degrees: float) -> None:
        """Tilt the plan diagonal that projects vertical by ``degrees``.

        The shear is ``e, n += k * (e - n) / 2``, which leaves ``e - n``
        (and so the page y of a plan point) untouched while sliding ``e + n``
        (page x) by an amount proportional to it. Elevation is not involved
        at all, so risers stay exactly vertical; the diagonal run picks up a
        horizontal component and tilts by ``atan(k * sqrt(3))``.
        """
        self.skew = math.tan(math.radians(degrees)) / math.sqrt(3.0)
        self._axis_dirs_cache = None   # the projected axes just moved

    def _project(self, e: float, n: float, z: float) -> Vec2:
        if self.skew:
            shift = self.skew * (e - n) / 2
            e, n = e + shift, n + shift
        return ((e + n) * _COS30, (e - n) * _SIN30 - z)

    def raw(self, p: Vec3) -> Vec2:
        if self.warp is not None:
            p = self.warp(p)
        e, n = _orient_plan(p[0], p[1], self.north_axis)
        e, n = _rotate_quadrant(e, n, self.quadrant)
        return self._project(e, n, p[2])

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
        sx, sy = self._project(e, n, 0.0)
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
# Extra fitting-first profiles only run when the normal fit leaves a small
# valve hard to read. Bounded, even on a drawing that can't gain space.
_NTS_FITTING_TRIALS = ((0.7, 1.4), (0.5, 2.1))
# World gaps at or below this (inches) are never stretched: weld root gaps
# and other modelling artifacts must stay visually negligible.
_NTS_TINY_INCHES = 0.30


def _build_nts_warp(points: list[Vec3], scale: float, min_mm: float,
                    max_mm: float, tiny_world: float,
                    keep: list[set[tuple[float, float]]] | None = None,
                    rigid: list[list[tuple[float, float, float]]] | None = None,
                    axis_fitting_spans: list[list[tuple[float, float]]] | None = None,
                    fitting_floor_mm: float = 0.0):
    """Monotonic per-axis remap; distances are clamped via the current page
    scale (mm targets / scale = world-unit targets).

    ``rigid`` is a per-axis list of ``(lo, hi, s)`` intervals to remap with one
    shared slope ``s`` instead of clamping gap by gap. It is what keeps runs
    that are **not parallel to a world axis** from being deformed. A run along
    a world axis draws at a page direction that depends only on which axis it
    is on, so any monotonic per-axis remap leaves it alone; a skewed run's page
    direction is ``(sx*dx, sy*dy, sz*dz)``, and the three local slopes have
    nothing to do with each other. Clamping them independently swings the run
    to an arbitrary angle -- and swings an elbow leg and the pipe welded to it,
    collinear in the model but sitting in different cells of the breakpoint
    grid, to *different* arbitrary angles. Measured on real sheets that came
    back from review, up to 47 degrees apart: the fitting visibly not on the
    pipe. Inside a rigid interval every axis uses the same ``s``, so a skewed
    run maps as ``p -> s*p + c``: direction exactly preserved, collinear stays
    collinear, parallel stays parallel. See ``_skew_rigid_spans``.

    ``rigid`` wins over ``keep`` where they overlap: a gap being scaled by a
    shared slope is not being ballooned to ``min_mm``, which is the only thing
    ``keep`` exists to prevent.

    ``keep`` is a per-axis list of coordinate *intervals* to leave at true
    proportion. The warp stretches short spans so they can be seen, but not
    every small gap is a span worth seeing: an eccentric reducer's two weld
    ends sit on centrelines half an inch to an inch apart, and blowing that
    up to ``min_mm`` puts a dog-leg in the pipeline seven times the size of
    the real offset -- and swamps the reducer's own flat side, which is the
    eccentricity drawn at proportion. See ``_eccentric_offset_pairs``.

    Any gap falling **wholly inside** a protected interval is left alone,
    rather than only a gap whose two ends *are* the interval. The stricter
    rule looked conservative and was simply broken: the moment anything else
    on the sheet sat at a coordinate between a reducer's two ends -- the rest
    of the spool, routinely, since the reducer straddles the run centreline
    -- the interval was subdivided, neither sub-gap matched the pair, and the
    offset was inflated after all. A protected interval is an inch wide at
    most, so no leg of pipe can hide inside one.
    """
    from bisect import bisect_left, bisect_right

    min_world = min_mm / scale
    max_world = max(max_mm, min_mm) / scale
    axes: list[tuple[list[float], list[float]]] = []
    for ax in range(3):
        protected = sorted(keep[ax]) if keep else []
        locked = sorted(rigid[ax]) if rigid else []
        vals = sorted({round(p[ax], 6) for p in points})
        # Reserve the floor across the actual fitting body, not per
        # arbitrary breakpoint: a centre point or crossing does not make it
        # two valves. Root-gap intervals stay out of the allocation.
        floors: dict[int, float] = {}
        for lo, hi in axis_fitting_spans[ax] if axis_fitting_spans else ():
            start = bisect_left(vals, lo)
            stop = bisect_right(vals, hi) - 1
            eligible = [i for i in range(start, stop)
                        if vals[i + 1] - vals[i] > tiny_world]
            if eligible:
                need = fitting_floor_mm / scale / len(eligible)
                for i in eligible:
                    floors[i] = max(floors.get(i, 0.0), need)
        src = [vals[0]]
        dst = [vals[0]]
        # ``locked`` is sorted and non-overlapping, so the only interval that
        # can contain a gap is the last one starting at or before it. Binary
        # search rather than scan, to keep this linear in the number of
        # coordinates on sheets that carry thousands of both.
        lows = [lo for lo, _hi, _s in locked]
        for i, v in enumerate(vals[1:]):
            gap = v - src[-1]
            shared = None
            if locked:
                j = bisect_right(lows, src[-1]) - 1
                if j >= 0 and v <= locked[j][1]:
                    shared = locked[j][2]
            if shared is not None:
                gap *= shared
            else:
                inside = any(lo <= src[-1] and v <= hi for lo, hi in protected)
                if gap > tiny_world and not inside:
                    gap = min(max(gap, min_world, floors.get(i, 0.0)), max_world)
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


# A direction component below this (inches) is modelling noise, not a second
# axis the run genuinely travels on. Far under anything a fabricator lays out,
# and far under the connection tolerance, so it never reclassifies a real run.
_SKEW_AXIS_FLOOR_INCHES = 1.0 / 64.0


def _skew_segments(runs: list[tuple[Vec3, Vec3]], points: list[Vec3],
                   tol: float, inch_factor: float) -> list[tuple[Vec3, Vec3]]:
    """Skewed runs, cut at every model point that sits on them.

    A run parallel to a world axis needs none of this: its page direction is
    the projected axis whatever the warp does to lengths. Everything else is
    cut into the pieces the sheet actually has landmarks on, so a piece can be
    compressed or stretched on its own without dragging its neighbours -- a
    45-degree elbow leg still gets stretched to a visible length beside the
    twenty-foot diagonal it welds onto.

    "Parallel to an axis" is judged **absolutely**, against a fabrication
    floor, not as a fraction of the run's own length. Two reasons it cannot
    be a fraction. A twenty-foot run that drifts two inches sideways is 1%
    off axis and still a skewed run -- left to the clamp it swings by
    degrees. And a fraction splits runs that are *collinear*: the same
    direction reads as skewed on the long pipe and as axis-parallel on the
    six-inch elbow leg welded to it, one gets a shared slope and the other
    gets clamped, and the kink this exists to remove comes back at a fifth
    of its size. The floor is well under anything a fabricator lays out, so
    only genuine modelling noise falls through it.
    """
    from bisect import bisect_left, bisect_right

    floor = _SKEW_AXIS_FLOOR_INCHES / inch_factor
    # One sorted index per axis, so a run only tests the points inside its own
    # coordinate slab rather than every point on the sheet -- the naive
    # product is runs x points, and both run to thousands on a large sheet.
    indexed = [sorted(points, key=lambda p, ax=ax: p[ax]) for ax in range(3)]
    keys = [[p[ax] for p in indexed[ax]] for ax in range(3)]

    segments: list[tuple[Vec3, Vec3]] = []
    for a, b in runs:
        d = geometry.sub(b, a)
        length = geometry.length(d)
        if length < 1e-9:
            continue
        if sum(1 for k in range(3) if abs(d[k]) > floor) < 2:
            continue
        u = tuple(c / length for c in d)
        # Take the slab that actually excludes the most: the run's narrowest
        # axis is not it. A flat 2D offset has zero extent in Z, and in a
        # mechanical room every point at that elevation is in the Z slab.
        slabs = []
        for ax in range(3):
            lo, hi = sorted((a[ax], b[ax]))
            slabs.append((bisect_left(keys[ax], lo - tol),
                          bisect_right(keys[ax], hi + tol), ax))
        start, stop, pick = min(slabs, key=lambda s: s[1] - s[0])
        box = [sorted((a[ax], b[ax])) for ax in range(3)]
        candidates = [p for p in indexed[pick][start:stop]
                      if all(box[ax][0] - tol <= p[ax] <= box[ax][1] + tol
                             for ax in range(3))]
        # Stations are the model's own points, never a point reconstructed
        # from t: the warp's breakpoints are the model coordinates rounded to
        # six places, and a claim whose edge misses one of them by a float ulp
        # stops covering the gap it was built for.
        stations = {0.0: a, length: b}
        for p in candidates:
            off = geometry.sub(p, a)
            t = sum(off[k] * u[k] for k in range(3))
            if t <= tol or t >= length - tol:
                continue
            if geometry.length(tuple(off[k] - t * u[k] for k in range(3))) <= tol:
                stations[t] = p
        ordered = [stations[t] for t in sorted(stations)]
        segments.extend(zip(ordered, ordered[1:]))
    return segments


def _skew_rigid_spans(proj: Projector, segments: list[tuple[Vec3, Vec3]],
                      tiny_world: float, min_mm: float, max_mm: float,
                      *, fitting_atoms: set[tuple[Vec3, Vec3]] | None = None,
                      fitting_floor_mm: float = 0.0,
                      ) -> list[list[tuple[float, float, float]]] | None:
    """Coordinate intervals the warp must remap with one shared slope.

    Each skewed segment asks for the slope that lands it in
    ``[min_mm, max_mm]`` on the page -- the same target the gap-by-gap clamp
    aims at -- and claims its own extent on each of the three axes. Because a
    claim covers all three axes at once, the segment maps as ``p -> s*p + c``:
    its direction is untouched, and two segments joined end to end stay in
    line however differently they are scaled.

    Two segments whose claims overlap on any axis cannot both have their way,
    since the axis remap is a function. Those are merged into one group under
    one slope, iterated to a fixed point so that in the end no two groups
    overlap anywhere. The degenerate outcome -- one group across the whole
    sheet -- is a sheet drawn at true proportion, which is the honest answer
    for geometry that cannot be axis-warped without bending.

    Takes the segments from ``_skew_segments``, which depend only on the
    model and are cut once for the whole warp loop. Returns None when the
    sheet is orthogonal, which is the common case: the warp is then built
    exactly as it was before this existed.
    """
    if not segments:
        return None

    # Page length of each segment as the warp is about to leave it: the rigid
    # map is p -> s*p + c, so its projected length is s * (unwarped projected
    # length) * scale. Measure unwarped, then solve for s. Sub-tolerance gaps
    # (modelled weld root gaps) are left alone, exactly as the clamp does.
    warp, proj.warp = proj.warp, None
    try:
        lengths: list[float | None] = []
        for a, b in segments:
            pa, pb = proj.raw(a), proj.raw(b)
            page = math.hypot(pb[0] - pa[0], pb[1] - pa[1]) * proj.scale
            # Sub-tolerance gaps are modelled weld root gaps. They ride the
            # group's slope like everything else, but they must not be the
            # thing that *sets* it: asking a 1/16" gap to reach nts_min_mm
            # would blow the group up by two orders of magnitude.
            lengths.append(None if page < 1e-9
                           or geometry.dist(a, b) <= tiny_world else page)
    finally:
        proj.warp = warp

    boxes = [[(round(min(a[ax], b[ax]), 6), round(max(a[ax], b[ax]), 6))
              for ax in range(3)] for a, b in segments]

    group = list(range(len(segments)))

    def root(i: int) -> int:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    # "No two groups overlap on any axis" is the same statement as "no two
    # *claims* from different groups overlap", because a group's claims are
    # exactly its members'. So one sweep per axis reaches the fixed point --
    # sort by lower edge, and chain each claim onto the run of claims it
    # touches. No iterating to convergence, and no pairwise comparison.
    for ax in range(3):
        order = sorted((i for i in range(len(segments))
                        if boxes[i][ax][1] > boxes[i][ax][0]),
                       key=lambda i: boxes[i][ax])
        reach = float("-inf")
        head = None
        for i in order:
            lo, hi = boxes[i][ax]
            if head is not None and lo < reach:
                group[root(i)] = root(head)
                reach = max(reach, hi)
            else:
                head, reach = i, hi

    # One slope per group, so relative proportions *inside* a group are fixed
    # whatever it is; all it decides is how big the group is beside the rest
    # of the sheet. Take the smallest slope that lifts the group's shortest
    # segment to nts_min_mm, then cap it so its longest stays under
    # nts_max_mm. When the group's own span ratio exceeds max/min the two
    # bounds cross and no slope satisfies both: the cap wins, so the sheet is
    # never blown off the page, and the group prints at true proportion --
    # the honest answer for geometry that cannot be axis-warped without
    # bending. Staying at 1.0 when neither bound bites keeps a group that is
    # already readable exactly where the model put it.
    bounds: dict[int, tuple[float, float]] = {}
    for i, page in enumerate(lengths):
        if page is None:
            continue
        r = root(i)
        lo, hi = bounds.get(r, (0.0, float("inf")))
        floor = min_mm
        if fitting_atoms and tuple(sorted(segments[i])) in fitting_atoms:
            floor = max(floor, fitting_floor_mm)
        bounds[r] = (max(lo, floor / page), min(hi, max_mm / page))
    slope: dict[int, float] = {}
    for r, (lo, hi) in bounds.items():
        slope[r] = min(max(1.0, lo), hi) if lo <= hi else hi

    spans: list[list[tuple[float, float, float]]] = []
    for ax in range(3):
        claims = sorted((boxes[i][ax][0], boxes[i][ax][1], slope.get(root(i), 1.0))
                        for i in range(len(segments))
                        if boxes[i][ax][1] > boxes[i][ax][0])
        merged: list[tuple[float, float, float]] = []
        for lo, hi, s in claims:
            if merged and lo < merged[-1][1] and s == merged[-1][2]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi), s)
            else:
                merged.append((lo, hi, s))
        spans.append(merged)
    return spans


# ---------------------------------------------------------------------------
# Isometric skew of flat 45-degree runs
#
# In a true isometric both plan axes project at 30 degrees, so a run that is
# flat to the ground but bearing 45/135/225/315 degrees -- half of it along
# each plan axis -- projects to a dead vertical line, indistinguishable from
# a riser or a downcomer. Drafters break the tie by hand with a visual trick:
# the diagonal run is drawn about 10 degrees off vertical. Nothing about the
# pipe changes, only the picture; the dimensions, cut lengths and BOM are all
# still taken from the true model.
#
# Projector.set_skew() is that trick as a plan shear. It moves ONLY the
# diagonal that would collide: risers stay exactly vertical, and the plan
# axes shift by about 2 degrees off 30 (a 45-degree line cannot be tilted by
# a projection that leaves both axes it is made of untouched -- something has
# to give, and 2 degrees on the axes buys 10 on the diagonal).
#
# It is applied only when the sheet actually has such a run, so an orthogonal
# spool -- the common case -- still draws as a textbook isometric.

# |dz| under this fraction of a run's length counts as flat to the ground.
_SKEW_FLAT_FRACTION = 0.05
# A flat run drawn within ~8.5 degrees of vertical is reading as a riser.
_SKEW_VERTICAL_TAN = 0.15


def _straight_runs(comps: list[tuple[Component, str]]) -> list[tuple[Vec3, Vec3]]:
    """The straight pipe centrelines the sheet draws, in world coordinates.

    Pipe bodies plus each leg of an elbow -- the elbow's end-to-end chord is
    deliberately excluded, since on a 90 it is a plan diagonal that is never
    drawn (the symbol turns at the corner).
    """
    runs: list[tuple[Vec3, Vec3]] = []
    for comp, _ref in comps:
        cls = classify(comp.type)
        eps = [p.xyz for p in comp.end_points]
        if len(eps) < 2:
            continue
        if cls == "PIPE":
            runs.append((eps[0], eps[1]))
        elif cls == "ELBOW" and comp.centre_points:
            corner = comp.centre_points[0].xyz
            runs.append((eps[0], corner))
            runs.append((corner, eps[1]))
    return runs


def _is_valve_symbol(comp: Component) -> bool:
    cls = classify(comp.type)
    return cls == "VALVE" or (
        cls in ("INSTRUMENT", "MULTIPORT") and is_instrument_valve(comp.skey))


def _inline_symbol_span(comp: Component, tolerance: float) -> tuple[Vec3, Vec3] | None:
    """A genuine two-port body; don't turn an angle valve into a chord."""
    if len(comp.end_points) != 2 or comp.branch1_points or comp.branch2_points:
        return None
    a, b = (p.xyz for p in comp.end_points)
    if geometry.dist(a, b) < 1e-9:
        return None
    if any(geometry.point_segment_distance(p.xyz, a, b) > tolerance
           for p in comp.centre_points):
        return None
    return a, b


def _fit_nts_projection(proj: Projector, options: RenderOptions, doc: PcfDocument,
                        comps: list[tuple[Component, str]], points: list[Vec3],
                        region: tuple[float, float, float, float],
                        reducer_runs: dict[int, tuple[Vec3, Vec3]]
                        ) -> tuple[Projector, list[int]]:
    """Fit schematic pipework, then spend space on small valves if needed.

    All candidates use the same monotone world warp and exact shared slopes,
    including angled assembly members. Only fit/projected coordinates are
    compared here; the original PCF never changes. A candidate that makes an
    already legible valve too small is not better.
    """
    from copy import copy

    inch = coord_to_inch_factor(doc.units_coords)
    tiny = _NTS_TINY_INCHES / inch
    tol = geometry.model_tolerance(doc)
    pipe_runs = _straight_runs(comps)
    valve_spans: dict[int, tuple[Vec3, Vec3]] = {}
    for idx, (comp, _ref) in enumerate(comps):
        if _is_valve_symbol(comp):
            span = _inline_symbol_span(comp, tol)
            if span:
                valve_spans[idx] = span

    # Apply the same slope rules to the bodies between the adjacent pipes,
    # or a rolled valve/flange/gasket can be pulled onto a different line.
    symbol_runs = []
    if valve_spans:
        for comp, _ref in comps:
            if (_is_valve_symbol(comp) or classify(comp.type) == "GASKET"
                    or looks_like_flange(comp.type, comp.description, comp.skey)):
                span = _inline_symbol_span(comp, tol)
                if span:
                    symbol_runs.append(span)
    runs = pipe_runs + symbol_runs
    skew_segments = _skew_segments(runs, points, tol, inch)
    keep = _eccentric_offset_pairs(doc, reducer_runs)

    def fit(candidate, min_mm, max_mm, *, axes=None, atoms=None, floor=0.0):
        for _ in range(_NTS_ITERATIONS):
            rigid = _skew_rigid_spans(
                candidate, skew_segments, tiny, min_mm, max_mm,
                fitting_atoms=atoms, fitting_floor_mm=floor)
            candidate.warp = _build_nts_warp(
                points, candidate.scale, min_mm, max_mm, tiny, keep, rigid,
                axis_fitting_spans=axes,
                fitting_floor_mm=floor)
            candidate.fit(points, region)

    def tilt(candidate):
        skew = min(20.0, max(0.0, options.skew_deg))
        if skew and _draws_flat_run_vertically(candidate, runs):
            candidate.set_skew(skew)
            candidate.fit(points, region)

    true = copy(proj)
    fit(proj, options.nts_min_mm, options.nts_max_mm)
    tilt(proj)
    target = max(0.0, options.nts_min_mm)

    def deficits(candidate):
        return {i: target - math.dist(candidate.page(a), candidate.page(b))
                for i, (a, b) in valve_spans.items()}

    def cost(values):
        small = [d for d in values.values() if d > 0.25]
        return len(small), sum(small)

    original = deficits(proj)
    best, best_deficits = proj, original
    if not cost(original)[0]:
        return best, []

    # Include all valve bodies in the priority fit, so an existing readable
    # valve is not sacrificed to win back space for a neighbour.
    axis_spans: list[list[tuple[float, float]]] = [[], [], []]
    for a, b in valve_spans.values():
        active = [i for i in range(3)
                  if abs(a[i] - b[i]) > _SKEW_AXIS_FLOOR_INCHES / inch]
        if len(active) == 1:
            ax = active[0]
            axis_spans[ax].append(tuple(sorted((round(a[ax], 6), round(b[ax], 6)))))
    atoms = {tuple(sorted(span)) for span in
             _skew_segments(list(valve_spans.values()), points, tol, inch)}
    for compression, boost in _NTS_FITTING_TRIALS:
        candidate = copy(true)
        max_mm = max(options.nts_min_mm, options.nts_max_mm * compression)
        fit(candidate, options.nts_min_mm * compression, max_mm,
            axes=axis_spans, atoms=atoms, floor=target * boost)
        tilt(candidate)
        candidate_deficits = deficits(candidate)
        if any(d <= 0.25 < candidate_deficits[i] for i, d in original.items()):
            continue
        if cost(candidate_deficits) < cost(best_deficits):
            best, best_deficits = candidate, candidate_deficits
        if not cost(best_deficits)[0]:
            break
    return best, [i for i, d in best_deficits.items() if d > 0.25]


def _draws_flat_run_vertically(proj: Projector,
                               runs: list[tuple[Vec3, Vec3]]) -> bool:
    """True when some run flat to the ground projects (near) vertical.

    Judged through the projector as configured, warp included: whether the
    collision actually happens on this sheet is a question about the picture,
    not about the model.
    """
    for a, b in runs:
        delta = geometry.sub(b, a)
        world_len = geometry.length(delta)
        if world_len < 1e-9 or abs(delta[2]) > _SKEW_FLAT_FRACTION * world_len:
            continue  # a riser or a sloped run: vertical is the honest answer
        pa, pb = proj.raw(a), proj.raw(b)
        dx, dy = pb[0] - pa[0], pb[1] - pa[1]
        if abs(dy) > 1e-9 and abs(dx) <= _SKEW_VERTICAL_TAN * abs(dy):
            return True
    return False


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
                 spread: float = 1.0, *, line_weight_scale: float = 1.0,
                 dimension_font_scale: float = 1.0, dimension_style: str = "auto",
                 heavy_dim_arrows: bool = False, font_style: str = "helvetica"):
        self.line_weight_scale = line_weight_scale
        self.pipe_weight_scale = 1.0
        self.dimension_font_scale = dimension_font_scale
        self.dimension_style = dimension_style
        self.heavy_dim_arrows = heavy_dim_arrows
        self.font_style = font_style
        self.pdf = pdf
        self.label_boxes: list[tuple[float, float, float, float]] = []
        self.crowded_callouts: list[str] = []
        # Solid geometry drawn so far; dimension placement scores candidate
        # positions against these segments to pick the least-colliding side.
        self.segments: list[tuple[Vec2, Vec2]] = []
        self.bounds = bounds  # labels are kept inside this (x, y, w, h)
        # Balloon crowding control: >1 pushes labels further apart with
        # longer leaders, <1 packs them tighter and tolerates near-touching.
        self.spread = spread
        self.pad = 0.6 * spread
        self.dim_tracks: list[tuple[Vec2, Vec2, Vec2, float]] = []
        self.weld_boxes: list[tuple[float, float, float, float]] = []
        self.dim_extensions: list[tuple[Vec2, Vec2]] = []
        self.distractors: list[tuple[str, float, float, str]] = []

    def record_distractor(self, kind: str, pt: Vec2, subtype: str = "") -> None:
        if math.isfinite(pt[0]) and math.isfinite(pt[1]):
            self.distractors.append((kind, float(pt[0]), float(pt[1]), subtype))

    def line(self, a: Vec2, b: Vec2, width: float = 0.4, record: bool = True) -> None:
        self.pdf.set_line_width(width * self.line_weight_scale * self.pipe_weight_scale)
        self.pdf.line(a[0], a[1], b[0], b[1])
        if record:
            self.segments.append((a, b))

    def dashed(self, a: Vec2, b: Vec2, width: float = 0.2, dash: float = 1.2,
               record: bool = False) -> None:
        self.pdf.set_line_width(width * self.line_weight_scale * self.pipe_weight_scale)
        with self.pdf.local_context():
            self.pdf.set_dash_pattern(dash=dash, gap=dash * 0.8)
            self.pdf.line(a[0], a[1], b[0], b[1])
        if record:
            self.segments.append((a, b))

    def polyline(self, pts: list[Vec2], width: float = 0.4, close: bool = False,
                 record: bool = True) -> None:
        self.pdf.set_line_width(width * self.line_weight_scale * self.pipe_weight_scale)
        for p, q in zip(pts, pts[1:]):
            self.pdf.line(p[0], p[1], q[0], q[1])
        if close and len(pts) > 2:
            self.pdf.line(pts[-1][0], pts[-1][1], pts[0][0], pts[0][1])
        if record:
            self.segments.extend(zip(pts, pts[1:]))
            if close and len(pts) > 2:
                self.segments.append((pts[-1], pts[0]))

    def circle(self, centre: Vec2, r: float, width: float = 0.3, fill: bool = False) -> None:
        self.pdf.set_line_width(width * self.line_weight_scale * self.pipe_weight_scale)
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

    def iso_text(self, baseline: Vec2, message: str, size: float,
                 along: Vec2, up: Vec2) -> None:
        """Draw text *skewed onto an isometric plane*, not merely rotated.

        ``along`` is the direction the baseline runs and ``up`` the direction
        the glyph strokes rise -- two projected world axes, so the letters lie
        on the same plane as the callout that carries them. Rotation alone
        cannot do this: it keeps the glyphs square to their own baseline,
        which reads as flat text pasted onto an isometric picture. What a
        drafter does by hand (and what AutoCAD's isometric text styles do) is
        rotate *and* oblique, which is exactly the linear map that sends the
        text-space axes onto the plane's two axes.

        The text is centred on ``baseline`` along the baseline direction: the
        half-width shift is applied before the transform, so it is carried
        onto the plane with everything else. The background is knocked out
        white first, in the same frame, so a value landing on a centreline
        stays readable -- and so that the knockout is the shape of the text
        rather than an upright box several times its size.
        """
        try:
            from fpdf.drawing_primitives import Transform
        except ImportError:  # fpdf2 < 2.8
            from fpdf.drawing import Transform

        self.pdf.set_font("Helvetica", size=size)
        width = self.pdf.get_string_width(message)
        cap = _cap_height_mm(size)
        x, y = baseline
        # PDF matrix [a b c d e f]: x' = a.x + c.y + e, y' = b.x + d.y + f.
        # Text space has x along the baseline and y *down*, so (1,0) -> along
        # and (0,1) -> -up.
        matrix = Transform(along[0], along[1], -up[0], -up[1], 0.0, 0.0)
        pad = 0.35
        with self.pdf.transform(matrix.about(x, y)):
            with self.pdf.local_context():
                self.pdf.set_fill_color(255, 255, 255)
                self.pdf.rect(x - width / 2 - pad, y - cap - pad,
                              width + 2 * pad, cap + 2 * pad, style="F")
            self.pdf.text(x - width / 2, y, message)

    def place_label(self, anchor: Vec2, w: float, h: float, away_from: Vec2,
                    min_leader: float = 5.0, avoid_geometry: bool = False,
                    clearance: float = 0.0) -> Vec2:
        """Find a label centre near anchor that avoids earlier labels.

        Candidates are swept around a *ring* of directions at increasing
        radius, ordered so the natural placement -- straight out from the
        drawing centre, shortest leader -- is tried first and still wins
        whenever it is free. The search used to run along that one ray only,
        which meant that once it walked past the edge of the drawing region
        ``_clamp`` pinned every remaining candidate to the same point and the
        rest of the budget was spent re-testing it.

        With ``avoid_geometry`` the drawn segments are scored as well as the
        earlier label boxes. That is what keeps a spool label off the pipeline
        it names: without it the placer knows only about other labels and will
        happily drop a box straight onto a centreline.

        ``clearance`` (page mm, before spread) widens the box for that
        geometry test only, so the label has to keep real whitespace rather
        than merely not intersect. Not intersecting is a low bar: a box whose
        edge grazes a centreline scores zero and is accepted at the shortest
        leader, which is how these came out legibly placed but visually
        crowded against the run.

        If nothing is clean, the least-bad candidate is returned rather than
        the anchor itself -- a label sitting exactly on its own component was
        the old fallback and it is the worst position available.
        """
        pos, box, _score = self._best_placement(
            anchor, w, h, away_from, min_leader, avoid_geometry, clearance)
        self.label_boxes.append(box)
        return pos

    def place_label_multi(self, anchors: list[Vec2], w: float, h: float,
                          away_from: Vec2, min_leader: float = 5.0,
                          avoid_geometry: bool = False, clearance: float = 0.0,
                          anchor_cost=None) -> tuple[Vec2, Vec2]:
        """Place one label, choosing among several places to *point at*.

        ``place_label`` is good at moving the box and cannot move the leader's
        foot, so a component that happens to have a fitting sitting on its
        anchor gets a leader landing on that fitting every time -- which is
        what a pipe with an olet welded on at its midpoint looks like. Given a
        list of anchors it scores each one's best placement and takes the pair
        that wins, so the callout can step along the run to somewhere clear.

        ``anchor_cost(anchor) -> float`` prices the anchor itself: a foot
        landing on a neighbouring fitting or a weld dot is bad however good
        the box above it is. Anchors are offered best-first, so a tie leaves
        the caller's preferred anchor (the midpoint) in place.

        Returns ``(anchor, position)``.
        """
        best: tuple[float, Vec2, Vec2, tuple] | None = None
        for anchor in anchors:
            pos, box, score = self._best_placement(
                anchor, w, h, away_from, min_leader, avoid_geometry, clearance)
            score += anchor_cost(anchor) if anchor_cost else 0.0
            if best is None or score < best[0]:
                best = (score, anchor, pos, box)
            if score <= 0.0:
                break       # the preferred anchor is clean; stop looking
        assert best is not None
        self.label_boxes.append(best[3])
        return best[1], best[2]

    def _best_placement(self, anchor: Vec2, w: float, h: float, away_from: Vec2,
                        min_leader: float, avoid_geometry: bool,
                        clearance: float, *, expanded: bool = False,
                        ) -> tuple[Vec2, tuple[float, float, float, float], float]:
        """The sweep behind ``place_label``, without committing the box.

        Split out so an anchor can be *scored* before it is chosen. Returns
        ``(position, box, score)``; a score of 0.0 means nothing was hit.
        """
        outward = _v2_norm(_v2_sub(anchor, away_from))
        if outward == (0.0, 0.0):
            outward = (0.7071, -0.7071)
        leader = min_leader * self.spread
        step = 2.5 * self.spread

        # Angular offsets from `outward`, nearest first, alternating sides.
        n_angles = 12 if expanded else 6
        angles = [0.0]
        for k in range(1, n_angles + 1):
            angles.extend((k * math.pi / n_angles, -k * math.pi / n_angles))
        rings = [leader + r * step * 1.6 for r in range(9 if expanded else 4)]

        # Cost of *wanting* a candidate, independent of what it collides with:
        # short leaders and small angles off outward are preferred.
        cands = sorted(
            ((dist, ang) for dist in rings for ang in angles),
            key=lambda da: 0.05 * da[0] + 0.4 * abs(da[1]),
        )

        grow = clearance * self.spread
        near = (self._segments_near(anchor, rings[-1] + max(w, h) + grow)
                if avoid_geometry else ())

        best: Vec2 | None = None
        best_box: tuple[float, float, float, float] | None = None
        best_score = 0.0
        for dist, ang in cands:
            ca, sa = math.cos(ang), math.sin(ang)
            direction = (outward[0] * ca - outward[1] * sa,
                         outward[0] * sa + outward[1] * ca)
            candidate = self._clamp(_v2_add(anchor, _v2_scale(direction, dist)), w, h)
            box = (candidate[0] - w / 2, candidate[1] - h / 2, w, h)
            if expanded and any(_boxes_overlap(box, other, 0.45)
                                for other in self.label_boxes + self.weld_boxes):
                continue
            score = 5.0 * sum(1 for other in self.label_boxes
                              if _boxes_overlap(box, other, self.pad))
            if avoid_geometry:
                # A clear box is not enough: trace the ink all the way to
                # its edge. A label may point *at* its own weld but must
                # not hide another one or bisect a dimension value.
                edge = _box_edge_toward(candidate, anchor, w, h)
                if _v2_len(_v2_sub(edge, anchor)) < 1.0:
                    score += 25.0
                for obstacle in self.label_boxes + self.weld_boxes:
                    if (_seg_hits_box(anchor, edge, obstacle)
                            and not _seg_hits_box(anchor, anchor, obstacle)):
                        score += 12.0
                for weld in self.weld_boxes:
                    if _boxes_overlap(box, weld, self.pad):
                        score += 15.0
                score += 4.0 * sum(_segs_cross(anchor, edge, p, q) for p, q in near)
            if near:
                # Graded, so that when nothing is clean the least-bad
                # candidate is the roomiest one rather than merely the one
                # with the shortest leader: crossing a line costs twice what
                # crowding it does. With no clearance asked for, the two
                # boxes are the same and this is the old flat count.
                clear_box = (box[0] - grow, box[1] - grow,
                             box[2] + 2 * grow, box[3] + 2 * grow)
                for p, q in near:
                    if not _seg_hits_box(p, q, clear_box):
                        continue
                    score += 3.0 if _seg_hits_box(p, q, box) else 1.5
            if score <= 0.0:
                return candidate, box, 0.0
            score += 0.05 * dist + 0.4 * abs(ang)
            if best is None or score < best_score:
                best, best_box, best_score = candidate, box, score

        if expanded and best is None:
            # Signal exhaustion without inventing a readable candidate.
            return anchor, (anchor[0] - w / 2, anchor[1] - h / 2, w, h), math.inf
        assert best is not None and best_box is not None
        return best, best_box, best_score

    def _segments_near(self, point: Vec2, radius: float) -> list[tuple[Vec2, Vec2]]:
        """Drawn segments whose bounding box comes within `radius` of `point`.

        Placement only ever moves a label a bounded distance from its anchor,
        so scoring it against every segment on the sheet is wasted work -- on
        a busy drawing that is thousands of segments per candidate position.
        """
        px, py = point
        near = []
        for p, q in self.segments:
            if (min(p[0], q[0]) - radius <= px <= max(p[0], q[0]) + radius
                    and min(p[1], q[1]) - radius <= py <= max(p[1], q[1]) + radius):
                near.append((p, q))
        return near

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
    if not 0.50 <= options.line_weight_scale <= 1.25:
        raise ValueError("line weight scale must be between 0.50 and 1.25")
    if not 0.8 <= options.dimension_font_scale <= 1.25:
        raise ValueError("dimension font scale must be between 0.8 and 1.25")
    if options.sheet_theme not in SHEET_THEMES:
        raise ValueError(f"sheet theme must be one of {SHEET_THEMES}")
    if options.bom_side not in BOM_SIDES:
        raise ValueError(f"bom side must be one of {BOM_SIDES}")
    if options.ink_color not in INK_COLORS:
        raise ValueError(f"ink color must be one of {tuple(INK_COLORS)}")
    if options.weld_mark_style not in WELD_MARK_STYLES:
        raise ValueError(f"weld mark style must be one of {WELD_MARK_STYLES}")
    if options.sw_style not in SW_STYLES:
        raise ValueError(f"socket-weld style must be one of {SW_STYLES}")
    if options.tiein_flange_style not in TIEIN_FLANGE_STYLES:
        raise ValueError(f"tie-in flange style must be one of {TIEIN_FLANGE_STYLES}")
    if options.font_style not in FONT_STYLES:
        raise ValueError(f"font style must be one of {FONT_STYLES}")
    if options.welded_supports not in WELDED_SUPPORT_STYLES:
        raise ValueError(f"welded supports style must be one of {WELDED_SUPPORT_STYLES}")
    if options.bolted_supports not in BOLTED_SUPPORT_STYLES:
        raise ValueError(f"bolted supports style must be one of {BOLTED_SUPPORT_STYLES}")
    if options.dimension_style not in ("auto", "leader"):
        raise ValueError("dimension style must be auto or leader")
    if options.not_to_scale and not (
            math.isfinite(options.nts_min_mm) and math.isfinite(options.nts_max_mm)
            and 0.0 < options.nts_min_mm <= options.nts_max_mm):
        raise ValueError("not-to-scale targets must be finite and satisfy "
                         "0 < nts-min-mm <= nts-max-mm")
    output_path = Path(output_path)
    warnings: list[str] = []

    page_w, page_h = _PAPERS.get(options.paper.lower(), _PAPERS["tabloid"])
    pdf = FPDF(orientation="landscape" if page_w >= page_h else "portrait",
               unit="mm", format=(page_h, page_w) if page_w >= page_h else (page_w, page_h))
    pdf.set_auto_page_break(False)
    pdf.add_page()
    if options.font_style != "helvetica":
        configure_pdf_font_style(pdf, options.font_style)
    pdf.set_text_color(0, 0, 0)
    pdf.set_draw_color(0, 0, 0)

    # ---- layout regions -------------------------------------------------
    border, bom_w, title_h, base_draw_region, bom_x = theme_layout_regions(
        options.sheet_theme, page_w, page_h, options.show_bom, bom_side=options.bom_side
    )
    draw_region = apply_spool_viewport(
        base_draw_region, options.spool_scale, options.spool_offset_x, options.spool_offset_y
    )
    spread = max(0.4, min(3.0, options.balloon_spread))
    canvas = _Canvas(
        pdf, bounds=draw_region, spread=spread,
        line_weight_scale=options.line_weight_scale,
        dimension_font_scale=options.dimension_font_scale,
        dimension_style=options.dimension_style,
        heavy_dim_arrows=options.heavy_dim_arrows,
        font_style=options.font_style,
    )

    comps: list[tuple[Component, str]] = []
    for pipeline in doc.pipelines:
        for comp in pipeline.real_components():
            comps.append((comp, pipeline.reference))
    if not comps:
        raise ValueError("document contains no drawable components")

    all_points = [p.xyz for comp, _ in comps for p in comp.all_points()]

    projector = Projector(options)
    projector.fit(all_points, draw_region)

    reducer_runs = _reducer_runs(doc)

    small_valves: list[int] = []
    if options.not_to_scale and len(all_points) > 1:
        projector, small_valves = _fit_nts_projection(
            projector, options, doc, comps, all_points, draw_region, reducer_runs)
    else:
        # Preserve the existing flat-diagonal drawing convention in to-scale
        # mode; it is independent of visual length compression.
        skew_deg = max(0.0, min(20.0, options.skew_deg))
        if skew_deg and _draws_flat_run_vertically(projector, _straight_runs(comps)):
            projector.set_skew(skew_deg)
            projector.fit(all_points, draw_region)

    draw_centre = (draw_region[0] + draw_region[2] / 2,
                   draw_region[1] + draw_region[3] / 2)

    # ---- optional isometric paper grid / cyan sketch pad ------------------
    if options.sheet_theme == "hand_drawn_grid":
        draw_cyan_iso_pad_background(canvas, page_w, page_h)
    elif options.show_iso_grid:
        _draw_iso_grid(canvas, draw_region)

    # Apply piping ink color for simplified_redliner or multi-color CAD layers
    base_ink = ink_rgb(options.ink_color)
    if options.color_cad_layers:
        pdf.set_draw_color(195, 25, 25)
        pdf.set_fill_color(195, 25, 25)
        pdf.set_text_color(195, 25, 25)
    elif base_ink != (0, 0, 0):
        pdf.set_draw_color(*base_ink)
        pdf.set_fill_color(*base_ink)
        pdf.set_text_color(*base_ink)

    # ---- optional jacketed piping underlay (drawn under core piping) ------
    jdoc: PcfDocument | None = None
    jcomps: list[tuple[Component, str]] = []
    if options.jacket_path:
        jdoc = load_jacket_document(options.jacket_path)
        for pl in jdoc.pipelines:
            for c in pl.real_components():
                jcomps.append((c, pl.reference))
        draw_jacket_underlay(canvas, projector, comps, jdoc)

    # ---- optional insulation envelope (drawn under core piping) -----------
    seed_key = options.drawing_no or (doc.pipelines[0].reference if doc.pipelines else "iso")
    mixed_main_rgb: tuple[int, int, int] | None = None
    mixed_contrast_rgb: tuple[int, int, int] | None = None
    mixed_contrast_ids: set[int] = set()
    if options.mixed_stroke_redline:
        mixed_main_rgb, mixed_contrast_rgb, mixed_contrast_ids = select_mixed_stroke_redline(
            comps, seed_key
        )
        pdf.set_draw_color(*mixed_main_rgb)
        pdf.set_fill_color(*mixed_main_rgb)
        pdf.set_text_color(*mixed_main_rgb)
    if options.add_insulation:
        draw_insulation_envelope(canvas, projector, comps, seed_key)

    # ---- symbol pass -----------------------------------------------------
    flange_face_pts, planes, flanged_ports = _assembly_planes(doc, projector)
    model_tol = geometry.model_tolerance(doc)
    doc_open_ends = geometry.open_ends(doc)
    open_flange_ids: set[int] = set()
    continuation_flange_ids: set[int] = set()
    for open_comp, open_pt in doc_open_ends:
        f_pt = flange_face_pts.get(id(open_comp))
        if f_pt is not None and geometry.dist(open_pt.xyz, f_pt) <= model_tol:
            open_flange_ids.add(id(open_comp))
    for cont in options.continuations:
        for c_obj, _cref in comps:
            f_pt = flange_face_pts.get(id(c_obj))
            if f_pt is not None and geometry.dist(cont.point, f_pt) <= model_tol:
                open_flange_ids.add(id(c_obj))
                continuation_flange_ids.add(id(c_obj))
    cap_orientations = _cap_orientations(doc)
    olet_header_pts = _olet_header_points(doc)
    olet_branch_conn = _olet_branch_connected(doc)
    flange_bar_mm = max(1.0, options.flange_bar_mm)
    anchors: dict[int, Vec2] = {}
    materials = doc.materials_descriptions()
    mat_item_codes = doc.materials_item_codes()
    pipe_stroke_scale = 1.0
    if options.thin_pipe:
        pipe_stroke_scale = _rng_for(f"{seed_key}:thin_pipe").uniform(0.25, 0.32) / 0.55
    canvas.pipe_weight_scale = pipe_stroke_scale
    try:
        for idx, (comp, _ref) in enumerate(comps):
            if mixed_main_rgb is not None and mixed_contrast_rgb is not None:
                c_rgb = mixed_contrast_rgb if idx in mixed_contrast_ids else mixed_main_rgb
                pdf.set_draw_color(*c_rgb)
                pdf.set_fill_color(*c_rgb)
                pdf.set_text_color(*c_rgb)
            try:
                mat_desc = (
                    materials.get(comp.item_code or "")
                    or materials.get(comp.get("MATERIAL-IDENTIFIER") or "")
                )
                anchor = _draw_component(canvas, projector, comp, doc,
                                         flange_face_pts, flange_bar_mm,
                                         olet_header_pts, olet_branch_conn,
                                         reducer_runs, planes, flanged_ports,
                                         mat_desc, cap_orientations,
                                         tiein_flange_style=options.tiein_flange_style,
                                         open_flange_ids=open_flange_ids)
            except Exception as exc:  # defensive: a bad record must not kill the sheet
                warnings.append(f"component {idx} ({comp.type}): not drawn ({exc})")
                anchor = None
            if anchor is not None:
                anchors[idx] = anchor
        if mixed_main_rgb is not None:
            pdf.set_draw_color(*mixed_main_rgb)
            pdf.set_fill_color(*mixed_main_rgb)
            pdf.set_text_color(*mixed_main_rgb)
    finally:
        canvas.pipe_weight_scale = 1.0

    # ---- welds (dots only) ------------------------------------------------
    # The numbered balloons are drawn as an overlay layer by the weld-tracking
    # system, not on the sheet -- but every weld's page position is still
    # captured here so the weld-map upload has something to anchor to.
    if options.ffw_as_shop:
        welds = derive_welds(doc, detect_ffw=options.detect_ffw,
                             spool_key=options.spool_key,
                             ffw_as_shop=True)
    else:
        welds = derive_welds(doc, detect_ffw=options.detect_ffw,
                             spool_key=options.spool_key)
    outlet_frames = _olet_outlet_weld_frames(welds, comps, anchors, olet_header_pts,
                                        projector, model_tol)
    weld_positions: list[WeldPosition] = []
    weld_dots: list[Vec2] = []
    if mixed_main_rgb is not None:
        pipe_ink = mixed_main_rgb
    elif options.color_cad_layers:
        pipe_ink = (195, 25, 25)
    else:
        pipe_ink = base_ink

    # Identify welds belonging to flanges (for dotless tie-in flanges & flange_tieins)
    flange_comps = [c for c, _r in comps if id(c) in flange_face_pts or classify(c.type) == "FLANGE"]
    flange_weld_numbers: set[int] = set()
    tiein_weld_reasons: dict[int, str] = {}
    for weld in welds:
        for fcomp in flange_comps:
            if any(geometry.dist(weld.xyz, ep.xyz) <= model_tol for ep in fcomp.end_points):
                flange_weld_numbers.add(weld.number)
                if id(fcomp) in open_flange_ids:
                    reason = ("continuation_flange"
                              if id(fcomp) in continuation_flange_ids
                              else "open_flange_boundary")
                    tiein_weld_reasons.setdefault(weld.number, reason)
                break

    # Precompute weld page dots and inline run axes when V6 sim weld flags are active
    raw_dots: list[Vec2] = []
    for weld in welds:
        frame = outlet_frames.get(weld.number)
        raw_dots.append(frame[0] if frame and options.not_to_scale else projector.page(weld.xyz))

    run_axes: dict[int, Vec2] = {}
    if options.add_weld_gaps or options.sw_style != "classic" or options.hand_x_welds:
        for weld in welds:
            axis = _weld_run_axis(weld, comps, projector, model_tol)
            if axis is not None:
                run_axes[weld.number] = axis

    hide_all_weld_marks = options.hide_weld_symbols or options.degrade_no_weld_dots
    gapped_welds: set[int] = set()
    if options.add_weld_gaps and not hide_all_weld_marks:
        eligible = [
            (weld.number, dot)
            for weld, dot in zip(welds, raw_dots)
            if weld.joint != "SW" and weld.source != "set-on" and weld.number in run_axes
            and not (options.tiein_flange_style in ("thin_bar_dotless", "mustang_cone") and weld.number in flange_weld_numbers)
        ]
        if eligible:
            gap_rng = _rng_for(f"{seed_key}:weld_gaps")
            gap_rng.shuffle(eligible)
            target_n = 1 if len(eligible) == 1 else max(
                1, round(len(eligible) * gap_rng.uniform(0.45, 0.70))
            )
            chosen_gap_dots: list[Vec2] = []
            for wno, wdot in eligible:
                if len(gapped_welds) >= target_n:
                    break
                if all(math.hypot(wdot[0] - cd[0], wdot[1] - cd[1]) >= 7.0
                       for cd in chosen_gap_dots):
                    gapped_welds.add(wno)
                    chosen_gap_dots.append(wdot)

    effective_pipe_w = 0.55 * options.line_weight_scale * pipe_stroke_scale
    for weld, dot in zip(welds, raw_dots):
        frame = outlet_frames.get(weld.number)
        weld_dots.append(dot)
        suppress_flange_dot = (
            options.tiein_flange_style in ("thin_bar_dotless", "mustang_cone")
            and weld.number in flange_weld_numbers
        )
        if not hide_all_weld_marks and not suppress_flange_dot:
            if weld.number in gapped_welds:
                canvas.weld_boxes.append((dot[0] - 1.5, dot[1] - 1.5, 3.0, 3.0))
                along = run_axes[weld.number]
                ext_dir = _iso_cross_dir(projector, along)
                draw_weld_root_gap(
                    canvas,
                    dot,
                    along,
                    ext_dir,
                    draw_centre,
                    units_coords=doc.units_coords,
                    weld_dots=raw_dots,
                    seed_text=f"{seed_key}:gap:{weld.number}",
                    ink=pipe_ink,
                    pipe_width=effective_pipe_w,
                )
            else:
                if options.hand_x_welds:
                    canvas.weld_boxes.append((dot[0] - 1.5, dot[1] - 1.5, 3.0, 3.0))
                    draw_hand_x_weld_symbol(
                        canvas,
                        dot,
                        along=run_axes.get(weld.number),
                        seed_text=f"{seed_key}:hx:{weld.number}",
                        sheet_seed=seed_key,
                        ink=pipe_ink,
                    )
                else:
                    if not (weld.joint == "SW" and options.sw_style == "dotless"):
                        canvas.weld_boxes.append((dot[0] - 1.2, dot[1] - 1.2, 2.4, 2.4))
                    _draw_weld_symbol(canvas, projector, weld, dot,
                                      outlet_axes=frame[1:] if frame else None,
                                      style=options.weld_mark_style,
                                      sw_style=options.sw_style,
                                      run_along=run_axes.get(weld.number),
                                      ink=pipe_ink)
        nps = format_nps(bore_to_nps(weld.bore, doc.units_bore)) if weld.bore else "?"
        weld_positions.append(WeldPosition(
            number=weld.number, label=weld.label, joint=weld.joint, nps=nps,
            x_mm=round(dot[0], 2), y_mm=round(dot[1], 2),
            world_x=weld.x, world_y=weld.y, world_z=weld.z,
            pipeline=weld.pipeline, description=weld.description,
            neighbors=" | ".join(weld.neighbors),
            uci=weld.uci or "",
            spool=weld.spool, notes=weld.notes,
        ))

    # ---- native PCF flow arrows (FLOW-ARROW items & component FLOW attrs) --
    native_flow_arrows = derive_flow_arrows(doc)
    if native_flow_arrows:
        _draw_native_flow_arrows(canvas, projector, native_flow_arrows, comps)

    # ---- spool labels + field-weld tags (hybrid mode) ----------------------
    if options.spool_key:
        _draw_spool_annotations(canvas, projector, comps, anchors, doc,
                                options.spool_key, welds, draw_centre, weld_dots=weld_dots)

    # ---- notes (before dims/callouts so both route around the block) -------
    effective_notes = list(options.notes)
    if options.ffw_allow_in > 0:
        allow_str = (f"{int(options.ffw_allow_in)}"
                     if float(options.ffw_allow_in).is_integer()
                     else f"{options.ffw_allow_in:g}")
        ffw_note = f'NOTE: ALL FFW INCLUDE +{allow_str}" IN CUT LENGTH'
        if ffw_note not in effective_notes:
            effective_notes.append(ffw_note)
    if jdoc is not None:
        j_note = "SHADED BAND INDICATES JACKETED PIPING"
        if j_note not in effective_notes:
            effective_notes.append(j_note)
    notes_in_appendix = bool(effective_notes) and not _draw_notes(
        canvas, effective_notes, draw_region, list(anchors.values())
    )

    # ---- NOT TO SCALE stamp (registered early so callouts route around) ----
    if options.not_to_scale:
        _draw_nts_stamp(canvas, draw_region, review=bool(small_valves))
        if small_valves:
            items = ", ".join(dict.fromkeys(comps[i][0].item_code or "unlisted"
                                             for i in small_valves))
            warnings.append(f"{len(small_valves)} valve(s) below page readability target "
                            f"(BOM item(s): {items}); split the sheet or choose a clearer view")

    # ---- continuations (before dims/callouts: they are the bigger blocks) ---
    drawn_continuations: list[Continuation] = []
    for cont in options.continuations:
        if not cont.label:
            continue
        _draw_continuation(canvas, projector, cont, doc, options, draw_centre)
        if not any(geometry.dist(cont.point, fp) <= model_tol
                   for fp in flange_face_pts.values()):
            canvas.record_distractor("bare_continuation", projector.page(cont.point),
                                     "native_continuation")
        drawn_continuations.append(cont)
        if not cont.resolved:
            warnings.append(
                f"continuation at {_coordinate_text(cont.point, doc, options)} "
                f"is labelled from the PCF's own reference ({cont.reference}) "
                "-- no drawing in this render set owns the other side of that "
                "joint")

    # ---- dimensions --------------------------------------------------------
    if mixed_main_rgb is not None:
        pdf.set_draw_color(*mixed_main_rgb)
        pdf.set_text_color(*mixed_main_rgb)
    elif options.color_cad_layers:
        pdf.set_draw_color(15, 115, 145)
        pdf.set_text_color(15, 115, 145)
    dimensions: list[Dimension] = []
    if options.show_dimensions:
        dimensions = infer_dimensions(doc)
        if options.dims_sidecar:
            dimensions = merge_with_sidecar(dimensions, load_sidecar(options.dims_sidecar))
        if jdoc is not None:
            for idx_j, (p3a, p3b, jtext) in enumerate(jacket_olet_dimensions(jdoc), start=1):
                dimensions.append(Dimension(
                    id=f"jacket-olet-{idx_j}",
                    kind="jacket",
                    p_from=p3a,
                    p_to=p3b,
                    landmark_from="JACKET OLET",
                    landmark_to="JACKET OLET",
                    text=jtext,
                ))
        for dim in dimensions:
            if dim.suppressed:
                continue
            if not _draw_dimension(canvas, projector, dim, doc.units_coords,
                                   draw_centre):
                warnings.append(
                    f"dimension {dim.landmark_from} -> {dim.landmark_to} "
                    f"({dim.computed_text(doc.units_coords)}) too small to draw "
                    f"-- it is in the sidecar but not on the sheet")

    # Keep extension lines out of dimension-vs-dimension scoring (shared
    # goalposts are desirable), but protect them from subsequent leaders.
    canvas.segments.extend(canvas.dim_extensions)

    # ---- callouts -----------------------------------------------------------
    if options.color_cad_layers or mixed_main_rgb is not None:
        pdf.set_draw_color(0, 0, 0)
        pdf.set_fill_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
    bom_rows = _build_bom(doc, comps)
    if jdoc is not None and jcomps:
        _append_jacket_bom(bom_rows, jdoc, jcomps)
    if options.ffw_allow_in or options.sw_pullback_in:
        cut_pieces = build_cutlist(
            doc,
            ffw_allow_in=options.ffw_allow_in,
            sw_pullback_in=options.sw_pullback_in,
        )
    else:
        cut_pieces = build_cutlist(doc)
    grouped = options.group_cuts_by_length and options.show_bom and options.show_cut_table
    if grouped:
        cut_rows, pipe_labels = _group_cut_rows(cut_pieces, comps, doc.units_coords)
    else:
        cut_rows = [(piece, 1) for piece in sorted(cut_pieces, key=lambda p: -p.cut_length)]
        pipe_labels = {c.comp_index: c.label for c in cut_pieces if c.comp_index is not None}
    callouts: list[Callout] = []
    if options.show_bom:
        callouts = _draw_callouts(canvas, projector, comps, anchors,
                                  bom_rows, pipe_labels, draw_centre,
                                  every_instance=options.balloon_every_instance,
                                  weld_dots=weld_dots,
                                  mat_item_codes=mat_item_codes)
        for c in callouts:
            canvas.record_distractor("inline_tag", (c.x_mm, c.y_mm), c.kind)

    if canvas.crowded_callouts:
        items = ", ".join(dict.fromkeys(canvas.crowded_callouts))
        warnings.append(f"{len(canvas.crowded_callouts)} boxed callout(s) could not avoid "
                        f"adjacent marks ({items}); review at print size or split the sheet")

    # ---- optional CAD clutter, pipe supports, flow arrows, continuations, distractors & redlines
    bom_rect = (
        (bom_x, border + 2, bom_w - 2, page_h - 2 * border - title_h - 4)
        if options.show_bom and bom_w > 0 else None
    )
    if options.add_pipe_supports:
        draw_pipe_support_symbols(canvas, options.sheet_theme, projector, comps,
                                  weld_dots, base_draw_region, seed_key)
    if options.add_flow_arrows and not native_flow_arrows:
        draw_flow_arrows(canvas, projector, comps, weld_dots, seed_key)
    if options.add_continuations:
        draw_dashed_continuations(canvas, doc, projector, comps, weld_dots,
                                  base_draw_region, seed_key)
    if options.add_offset_triangles:
        draw_offset_triangles(canvas, projector, comps, weld_dots,
                              base_draw_region, seed_key)
    if options.heavy_dim_arrows:
        draw_stacked_dim_chains(canvas, projector, comps, weld_dots,
                                base_draw_region, seed_key)
    if options.add_clutter:
        draw_cad_clutter(canvas, options.sheet_theme, base_draw_region,
                         anchors, weld_dots, welds, seed_key)
    if options.add_distractors:
        draw_hard_distractors(canvas, base_draw_region, bom_rect, weld_dots,
                              seed_key, proj=projector, comps=comps)
    if options.add_redlines:
        draw_cad_redlines(canvas, base_draw_region, weld_dots, seed_key)
    if options.tiein_flange_style != "default":
        draw_tiein_flange_annotations(
            canvas,
            options.tiein_flange_style,
            doc,
            projector,
            comps,
            flange_face_pts,
            open_flange_ids,
            weld_dots,
            base_draw_region,
            seed_key,
        )

    # ---- V9 opt-in realism flags: welded/bolted supports, pipe item boxes, detail inset
    def _next_support_bom_item() -> str:
        existing_items = {str(r["item"]) for r in bom_rows.values()}
        numeric = [int(s) for s in existing_items if s.isdigit()]
        cand = (max(numeric) + 1) if numeric else (len(bom_rows) + 1)
        while str(cand) in existing_items:
            cand += 1
        return str(cand)

    if options.welded_supports != "none":
        ws_item = _next_support_bom_item()
        ws_desc = WELDED_SUPPORT_BOM_DESCS[options.welded_supports]
        ws_placed = draw_welded_supports(
            canvas,
            options.welded_supports,
            projector,
            comps,
            weld_dots,
            base_draw_region,
            seed_key,
            ws_item,
            hand_x_welds=options.hand_x_welds,
            hide_weld_marks=hide_all_weld_marks,
            ink=pipe_ink,
        )
        if ws_placed:
            host_comp0 = ws_placed[0]["comp"]
            host_nps0 = (
                format_nps(bore_to_nps(host_comp0.bore, doc.units_bore))
                if host_comp0.bore else "?"
            )
            ws_order = max((r["order"] for r in bom_rows.values()), default=-1) + 1
            bom_rows[("SIM_WELDED_SUPPORT", ws_item, options.welded_supports)] = {
                "order": ws_order,
                "item": ws_item,
                "description": ws_desc,
                "nps": host_nps0,
                "class": "SUPPORT",
                "qty": len(ws_placed),
                "length_in": 0.0,
                "weight": 0.0,
                "_callout_ids": set(),
                "_ucis": set(),
            }
            for sup in ws_placed:
                hcomp = sup["comp"]
                hnps = (
                    format_nps(bore_to_nps(hcomp.bore, doc.units_bore))
                    if hcomp.bore else "?"
                )
                hsch = _extract_component_schedule(hcomp, doc, materials, options)
                hpipe_desc = (
                    hcomp.description
                    or materials.get(hcomp.item_code or "")
                    or materials.get(hcomp.get("MATERIAL-IDENTIFIER") or "")
                    or "PIPE"
                )
                next_wno = (max((w.number for w in weld_positions), default=0) + 1)
                wx_mm, wy_mm = sup["x_mm"], sup["y_mm"]
                wxyz = sup["world_xyz"]
                weld_dots.append((wx_mm, wy_mm))
                if not hide_all_weld_marks:
                    canvas.weld_boxes.append((wx_mm - 1.2, wy_mm - 1.2, 2.4, 2.4))
                weld_positions.append(WeldPosition(
                    number=next_wno,
                    label="SW",
                    joint="FW",
                    nps=hnps,
                    x_mm=wx_mm,
                    y_mm=wy_mm,
                    world_x=round(wxyz[0], 4),
                    world_y=round(wxyz[1], 4),
                    world_z=round(wxyz[2], 4),
                    pipeline=sup["pipeline"],
                    description=ws_desc,
                    neighbors=f"{hpipe_desc} | {ws_desc}",
                    uci="",
                    spool="",
                    notes="Welded Support",
                    schedule=hsch,
                ))
                welds.append(Weld(
                    number=next_wno,
                    label="SW",
                    joint="FW",
                    source="welded_support",
                    x=round(wxyz[0], 4),
                    y=round(wxyz[1], 4),
                    z=round(wxyz[2], 4),
                    bore=hcomp.bore,
                    gap=None,
                    pipeline=sup["pipeline"],
                    description=ws_desc,
                    uci=None,
                    neighbors=[hpipe_desc, ws_desc],
                    notes="Welded Support",
                ))

    if options.bolted_supports != "none":
        bs_item = _next_support_bom_item()
        bs_desc = BOLTED_SUPPORT_BOM_DESCS[options.bolted_supports]
        bs_placed = draw_bolted_supports(
            canvas,
            options.bolted_supports,
            projector,
            comps,
            weld_dots,
            base_draw_region,
            seed_key,
            bs_item,
            ink=(0, 0, 0),
        )
        if bs_placed:
            host_comp0 = bs_placed[0]["comp"]
            host_nps0 = (
                format_nps(bore_to_nps(host_comp0.bore, doc.units_bore))
                if host_comp0.bore else "?"
            )
            bs_order = max((r["order"] for r in bom_rows.values()), default=-1) + 1
            bom_rows[("SIM_BOLTED_SUPPORT", bs_item, options.bolted_supports)] = {
                "order": bs_order,
                "item": bs_item,
                "description": bs_desc,
                "nps": host_nps0,
                "class": "SUPPORT",
                "qty": len(bs_placed),
                "length_in": 0.0,
                "weight": 0.0,
                "_callout_ids": set(),
                "_ucis": set(),
            }

    if options.add_pipe_item_boxes:
        draw_pipe_item_boxes(
            canvas,
            projector,
            comps,
            weld_dots,
            base_draw_region,
            seed_key,
            ink=(0, 0, 0),
        )

    if options.add_detail_inset:
        projected_pipe_pts = [projector.page(p) for p in all_points]
        draw_detail_inset(
            canvas,
            base_draw_region,
            projected_pipe_pts,
            weld_dots,
            seed_key,
        )

    # ---- furniture ----------------------------------------------------------
    if base_ink != (0, 0, 0) and options.sheet_theme == "simplified_redliner":
        pdf.set_draw_color(*base_ink)
        pdf.set_text_color(*base_ink)
    else:
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
    if options.sheet_theme == "classic":
        _draw_border(canvas, page_w, page_h, border)
        _draw_north_arrow(canvas, projector, (base_draw_region[0] + 8, base_draw_region[1] + 10))
    else:
        draw_themed_border(canvas, options.sheet_theme, page_w, page_h, border)
        draw_themed_north_arrow(canvas, options.sheet_theme, projector,
                                (base_draw_region[0] + 8, base_draw_region[1] + 10))
    bom_truncated, remaining_cuts = False, []
    if options.show_bom or options.sheet_theme == "hand_drawn_grid":
        if options.sheet_theme == "classic":
            bom_truncated, remaining_cuts = _draw_bom_panel(
                canvas, bom_rows, cut_rows, welds, doc,
                x=bom_x, y=border + 2,
                w=bom_w - 2, h=page_h - 2 * border - title_h - 4,
                show_cut_table=options.show_cut_table,
                show_weld_summary=options.show_weld_summary, grouped_cuts=grouped)
        else:
            bom_truncated = draw_themed_bom_panel(
                canvas, options.sheet_theme, bom_rows, welds, doc,
                x=bom_x, y=border + 2,
                w=bom_w - 2, h=page_h - 2 * border - title_h - 4,
                show_weld_summary=options.show_weld_summary,
                seed_text=seed_key,
                blank_bom=options.blank_bom,
            )
    if bom_truncated:
        warnings.append("BOM truncated on the sheet -- split this drawing into smaller spools")
        _draw_overflow_warning(canvas, base_draw_region, "BOM")
    if options.sheet_theme == "classic":
        _draw_title_block(canvas, doc, options, x=border, y=page_h - border - title_h,
                          w=page_w - 2 * border, h=title_h)
    else:
        draw_themed_title_block(canvas, options.sheet_theme, doc, options,
                                x=border, y=page_h - border - title_h,
                                w=page_w - 2 * border, h=title_h,
                                seed_text=seed_key)

    if notes_in_appendix:
        # The strip outside the border cannot collide with drawing content.
        cut_pages = _cut_appendix_page_count(len(remaining_cuts), page_h, border)
        canvas.text((page_w / 2, border - 1.5),
                    f"NOTES CONTINUED ON PAGE {2 + cut_pages}", size=7)
    if remaining_cuts:
        _draw_cut_appendix(canvas, remaining_cuts, doc, options, page_w, page_h, border,
                           grouped_cuts=grouped)
    if notes_in_appendix:
        _draw_notes_appendix(canvas, effective_notes, doc, options, page_w, page_h, border)

    pages = pdf.page_no()
    if pages > 1:
        causes = []
        if remaining_cuts:
            causes.append("cut list")
        if notes_in_appendix:
            causes.append("drawing notes")
        suggestion = ("Try --group-cuts-by-length for long cut lists, or split the drawing."
                      if remaining_cuts and not grouped else "Consider splitting the drawing.")
        warnings.append(f"Multi-page isometric: {pages} PDF pages "
                        f"({' and '.join(causes)} continuation); "
                        f"weld coordinates refer to page 1. {suggestion}")

    pdf.output(str(output_path))

    bom_lines = [
        BomLine(item=str(r["item"]), description=r["description"], nps=r["nps"],
                cls=r["class"], qty=r["qty"], length_in=round(r["length_in"], 3),
                weight=round(r["weight"], 3),
                ucis=";".join(sorted(r["_ucis"])))
        for r in sorted(bom_rows.values(),
                        key=lambda r: (1 if r.get("role") == "jacket" else 0,
                                       _item_sort_key(r["item"])))
    ]

    # ---- finalize exact distractor & tie-in flange coordinates -------------
    norm_scale = 1000.0 / float(page_w)
    weld_norm_pts = [(w.x_mm * norm_scale, w.y_mm * norm_scale) for w in weld_positions]

    # Straight pipe midpoints >= 35 canvas units from every weld
    min_pipe_mid_mm = 35.0 * page_w / 1000.0
    bx, by, bw, bh = base_draw_region
    for comp, _ref in comps:
        if classify(comp.type) != "PIPE" or len(comp.end_points) < 2:
            continue
        p0 = projector.page(comp.end_points[0].xyz)
        p1 = projector.page(comp.end_points[-1].xyz)
        if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 4.0:
            continue
        for frac in (0.5, 0.35, 0.65, 0.25, 0.75):
            cand = (p0[0] + (p1[0] - p0[0]) * frac, p0[1] + (p1[1] - p0[1]) * frac)
            if not (bx <= cand[0] <= bx + bw and by <= cand[1] <= by + bh):
                continue
            if all(math.hypot(cand[0] - wx, cand[1] - wy) >= min_pipe_mid_mm
                   for wx, wy in weld_dots):
                canvas.record_distractor("straight_pipe_mid", cand, "pipe_run")
                break

    # Bare open pipe ends with no flange and no weld at the boundary
    for open_comp, open_pt in doc_open_ends:
        if id(open_comp) in flange_face_pts:
            continue
        if classify(open_comp.type) != "PIPE":
            continue
        canvas.record_distractor("bare_continuation", projector.page(open_pt.xyz),
                                 "bare_pipe_end")

    min_clear_by_kind = {
        "straight_pipe_mid": 35.0,
        "bare_continuation": 10.0,
        "valve_center": 4.0,
    }
    distractors_out: list[DistractorPoint] = []
    seen_by_kind: dict[str, list[tuple[float, float]]] = {}
    for kind, x_mm_raw, y_mm_raw, subtype in canvas.distractors:
        if kind not in _ALL_DISTRACTOR_KINDS:
            continue
        if not (0.0 <= x_mm_raw <= page_w and 0.0 <= y_mm_raw <= page_h):
            continue
        x_norm = round(x_mm_raw * norm_scale, 2)
        y_norm = round(y_mm_raw * norm_scale, 2)
        min_clear = min_clear_by_kind.get(kind, 6.0)
        if any(math.hypot(x_norm - wx, y_norm - wy) < min_clear
               for wx, wy in weld_norm_pts):
            continue
        prev = seen_by_kind.setdefault(kind, [])
        if any(math.hypot(x_norm - px, y_norm - py) < 2.0 for px, py in prev):
            continue
        prev.append((x_norm, y_norm))
        distractors_out.append(DistractorPoint(
            kind=kind,
            x_mm=round(x_mm_raw, 2),
            y_mm=round(y_mm_raw, 2),
            x=x_norm,
            y=y_norm,
            subtype=subtype,
        ))

    flange_tieins_out: list[FlangeTieIn] = [
        FlangeTieIn(
            weld_number=w.number,
            x_mm=w.x_mm,
            y_mm=w.y_mm,
            x=round(w.x_mm * norm_scale, 2),
            y=round(w.y_mm * norm_scale, 2),
            joint=w.joint or "",
            label=w.label,
            nps=w.nps,
            reason=tiein_weld_reasons[w.number],
        )
        for w in weld_positions
        if w.number in tiein_weld_reasons
    ]

    return RenderResult(
        pdf_path=output_path,
        page_width_mm=page_w,
        page_height_mm=page_h,
        welds=weld_positions,
        dimensions=dimensions,
        cut_pieces=cut_pieces,
        drawing_cut_labels=pipe_labels if grouped else None,
        bom=bom_lines,
        callouts=callouts,
        continuations=drawn_continuations,
        flow_arrows=native_flow_arrows,
        distractors=distractors_out,
        flange_tieins=flange_tieins_out,
        bom_truncated=bom_truncated,
        cut_truncated=False,  # overflow rows are included on continuation pages
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Spool annotations (hybrid distance-split mode)


def _box_edge_toward(pos: Vec2, target: Vec2, w: float, h: float) -> Vec2:
    """Where the ray pos->target crosses the w x h box centred on pos."""
    d = _v2_sub(target, pos)
    tx = (w / 2) / abs(d[0]) if abs(d[0]) > 1e-9 else float("inf")
    ty = (h / 2) / abs(d[1]) if abs(d[1]) > 1e-9 else float("inf")
    return _v2_add(pos, _v2_scale(d, min(tx, ty, 1.0)))


# The sheet's reading size, in points. The fab/spool label set it -- it is
# the mark a fabricator on a noisy shop floor has to read first -- and the
# dimension values and title-block entries are held to the same size, because
# they are read in the same conditions and at the same arm's length. They used
# to be 6.0 and 6.5/5.0 against the label's 8, which read as small print.
_SHEET_FONT = 8.0

# Whitespace a spool label must keep from any drawn line, in page mm before
# spread. Merely not intersecting is not enough: a box that grazes a
# centreline is legible but reads as crowded onto the run it names.
_SPOOL_LABEL_CLEARANCE_MM = 2.2

# How far off the centreline an "F.W." tag stands, in page mm before spread.
# Clear of a 0.55 mm run line and its weld dot, close enough to still read as
# belonging to that joint.
_FW_STANDOFF_MM = 3.6


def _draw_spool_annotations(canvas: _Canvas, proj: Projector,
                            comps: list[tuple[Component, str]],
                            anchors: dict[int, Vec2], doc: PcfDocument,
                            spool_key: str, welds: list[Weld],
                            draw_centre: Vec2, *, weld_dots: list[Vec2] | None = None) -> None:
    """Label each spool region and tag every inter-spool joint "F.W.".

    The dashed-outline labels distinguish spool ids from the square material
    callouts; the F.W. tags declare on the sheet face the field welds that
    the welds CSV declares in its notes column. Tags follow the rendered weld.
    """
    spool_of = component_spools(doc, spool_key)
    groups: dict[str, list[int]] = {}
    for idx, value in enumerate(spool_of):
        if value is not None:
            groups.setdefault(value, []).append(idx)

    for value, members in groups.items():
        pts = []
        for idx in members:
            point = anchors.get(idx)
            if point is None:
                comp_points = comps[idx][0].all_points()
                if not comp_points:
                    continue
                point = proj.page(comp_points[0].xyz)
            pts.append(point)
        if not pts:
            continue
        centroid = (sum(p[0] for p in pts) / len(pts),
                    sum(p[1] for p in pts) / len(pts))
        anchor = min(pts, key=lambda p: _v2_len(_v2_sub(p, centroid)))
        canvas.pdf.set_font("Helvetica", size=_SHEET_FONT)
        w = canvas.pdf.get_string_width(value) + 4.0
        h = 5.0
        # Spool labels are the first thing placed on the sheet, so without
        # geometry avoidance the very first candidate is accepted whatever it
        # lands on -- which is how these ended up struck through by the run
        # they name.
        pos = canvas.place_label(anchor, w, h, draw_centre, min_leader=12.0,
                                 avoid_geometry=True,
                                 clearance=_SPOOL_LABEL_CLEARANCE_MM)
        corners = [(pos[0] - w / 2, pos[1] - h / 2), (pos[0] + w / 2, pos[1] - h / 2),
                   (pos[0] + w / 2, pos[1] + h / 2), (pos[0] - w / 2, pos[1] + h / 2)]
        # Knock out whatever is behind the text before drawing it: even a
        # near miss leaves a centreline running through the letters.
        with canvas.pdf.local_context():
            canvas.pdf.set_fill_color(255, 255, 255)
            canvas.pdf.rect(pos[0] - w / 2, pos[1] - h / 2, w, h, style="F")
        for a, b in zip(corners, corners[1:] + corners[:1]):
            canvas.dashed(a, b, width=0.25, dash=0.9)
        canvas.text((pos[0], pos[1] + 1.0), value, size=_SHEET_FONT)
        edge = _box_edge_toward(pos, anchor, w, h)
        if _v2_len(_v2_sub(anchor, edge)) > 1.0:
            canvas.dashed(edge, anchor, width=0.2, dash=0.9)

    for i, weld in enumerate(welds):
        if weld.notes != "Field Weld":
            continue
        dot = weld_dots[i] if weld_dots is not None else proj.page(weld.xyz)
        canvas.pdf.set_font("Helvetica", size=6)
        w = canvas.pdf.get_string_width("F.W.") + 1.6
        h = 3.2
        along = None
        if weld.insert_toward is not None:
            along = _v2_norm(_v2_sub(proj.page(weld.insert_toward), dot))
        if along in (None, (0.0, 0.0)):
            # No pipe-like neighbour to take a direction from: fall back to
            # the free-placed horizontal tag with a leader.
            pos = canvas.place_label(dot, w, h, draw_centre, min_leader=3.5)
            canvas.text((pos[0], pos[1] + 0.8), "F.W.", size=6)
            edge = _box_edge_toward(pos, dot, w, h)
            if _v2_len(_v2_sub(dot, edge)) > 2.0:
                canvas.line(edge, dot, width=0.2, record=False)
            continue

        # Set parallel to the centreline and stood off it, the way a field
        # weld is tagged by hand. Free-placed horizontally the tag came to
        # rest across the pipe at whatever angle the run happened to be, and
        # four letters lying over a centreline are not readable.
        angle = math.degrees(math.atan2(-along[1], along[0]))
        if angle > 90 or angle < -90:
            angle += 180          # never upside down
        off = _v2_perp(along)
        away = _v2_sub(dot, draw_centre)
        if off[0] * away[0] + off[1] * away[1] < 0:
            off = _v2_scale(off, -1.0)      # stand it off outwards
        pos = _v2_add(dot, _v2_scale(off, _FW_STANDOFF_MM * canvas.spread))
        # Knock the background out before drawing: a near miss still leaves a
        # centreline or an extension line running through the letters. The
        # knockout is rotated *with* the text -- squared to the page it is
        # much taller than the glyphs at 30 degrees and takes a bite out of
        # the run line and the weld dot it is standing next to.
        with canvas.pdf.local_context():
            canvas.pdf.set_fill_color(255, 255, 255)
            with canvas.pdf.rotation(angle, pos[0], pos[1]):
                canvas.pdf.rect(pos[0] - w / 2, pos[1] - h / 2, w, h, style="F")
        # Reserved against the upright AABB, which is the conservative box.
        box = _text_aabb(pos, w, h, angle)
        canvas.text((pos[0], pos[1] + 0.8), "F.W.", size=6, angle=angle)
        canvas.label_boxes.append(box)


# ---------------------------------------------------------------------------
# Continuation callouts
#
# Every point where the piping runs off the sheet is marked with the run
# carried a little past the hand-off, an arrowhead on the end of it, and a
# block naming the drawing it continues onto plus the plant coordinates of
# that point. The coordinates are what lets a fitter or a surveyor tie the
# two sheets together in the field without hunting for the matching end, so
# they are printed whether or not the drawing name resolved.
#
# The name is the NEXT RENDERED DRAWING. It cannot come from the PCF: the
# file knows only which *pipeline or spool* carries on, and a sheet is not a
# spool -- a distance split puts several spools on one drawing. See
# continuations.py for how the set of sheets is cross-matched. The file's own
# reference is used only as a last resort, and says so in the warnings.

_CONT_FONT = 5.2
_CONT_CAP = _cap_height_mm(_CONT_FONT)
_CONT_STUB_MM = 5.5          # how far the run is carried past the hand-off
_CONT_PAD_MM = 1.1           # padding inside the block
_CONT_LINE_MM = 2.6          # line pitch inside the block
_CONT_CLEARANCE_MM = 1.6     # whitespace the block keeps from drawn geometry


def _coordinate_lines(point: Vec3, doc: PcfDocument,
                      options: RenderOptions) -> list[str]:
    """The hand-off point as plant coordinates, in two printable lines.

    Written as North / East / Elevation because that is what the model's
    coordinates *are* once ``north_axis`` has said which way the plan is
    turned -- the same orientation the north arrow on this sheet shows. The
    viewing quadrant is deliberately not applied: it picks the corner the
    drawing is seen from and moves nothing in the plant.
    """
    east, north = _orient_plan(point[0], point[1], options.north_axis)
    inch = coord_to_inch_factor(doc.units_coords)

    def fmt(value: float) -> str:
        return format_feet_inches(value * inch, force_feet=True)

    return [f"N {fmt(north)}   E {fmt(east)}", f"EL {fmt(point[2])}"]


def _coordinate_text(point: Vec3, doc: PcfDocument,
                     options: RenderOptions) -> str:
    return "  ".join(_coordinate_lines(point, doc, options))


def _draw_continuation(canvas: _Canvas, proj: Projector, cont: Continuation,
                       doc: PcfDocument, options: RenderOptions,
                       draw_centre: Vec2) -> None:
    """One continuation mark: arrow along the run + the drawing/coords block."""
    at = proj.page(cont.point)
    out: Vec2 | None = None
    if cont.inboard is not None:
        out = _v2_norm(_v2_sub(at, proj.page(cont.inboard)))
    if not out or out == (0.0, 0.0):
        out = _v2_norm(_v2_sub(at, draw_centre)) or (0.7071, -0.7071)

    tip = _v2_add(at, _v2_scale(out, _CONT_STUB_MM))
    canvas.line(at, tip, width=0.35)
    _draw_arrowhead(canvas, tip, _v2_scale(out, -1.0))

    lines = [f"CONT ON {cont.label}", *_coordinate_lines(cont.point, doc, options)]
    canvas.pdf.set_font("Helvetica", size=_CONT_FONT)
    text_w = max(canvas.pdf.get_string_width(line) for line in lines)
    w = text_w + 2 * _CONT_PAD_MM
    h = len(lines) * _CONT_LINE_MM + 2 * _CONT_PAD_MM - (_CONT_LINE_MM - _CONT_CAP)
    pos = canvas.place_label(tip, w, h, draw_centre, min_leader=7.0,
                             avoid_geometry=True, clearance=_CONT_CLEARANCE_MM)

    with canvas.pdf.local_context():
        canvas.pdf.set_fill_color(255, 255, 255)
        canvas.pdf.set_line_width(0.3)
        canvas.pdf.rect(pos[0] - w / 2, pos[1] - h / 2, w, h, style="DF")
    top = pos[1] - h / 2 + _CONT_PAD_MM + _CONT_CAP
    for n, line in enumerate(lines):
        canvas.text((pos[0], top + n * _CONT_LINE_MM), line, size=_CONT_FONT)

    edge = _box_edge_toward(pos, tip, w, h)
    if _v2_len(_v2_sub(tip, edge)) > 0.8:
        canvas.line(edge, tip, width=0.15)


# ---------------------------------------------------------------------------
# Component symbols


def _olet_header_points(doc: PcfDocument) -> dict[int, tuple[Vec3, Vec3]]:
    """For each olet, the two end points of the header run it sits on.

    A set-on olet record carries only its CENTRE-POINT (on the header
    centreline) and its branch point -- it has no end points of its own, and
    it lands mid-pipe so the connectivity graph does not join it to the
    header either. To draw the fitting *tangent to the pipeline*, as a
    fabricator expects, we have to go and find the run its centre lies on.

    Returns the run's own end points rather than a direction, so the caller
    can project both. The header is *drawn* as the straight page segment
    between those two projections, so a direction taken from them is exactly
    parallel to the line on the sheet -- which a direction sampled a short
    way along the axis is not, once the not-to-scale warp has had its way.
    """
    comps = doc.real_components()
    tol = geometry.model_tolerance(doc)
    out: dict[int, tuple[Vec3, Vec3]] = {}
    for comp in comps:
        if classify(comp.type) != "OLET" or not comp.centre_points:
            continue
        centre = comp.centre_points[0].xyz
        for other in comps:
            if other is comp or len(other.end_points) < 2:
                continue
            a, b = other.end_points[0].xyz, other.end_points[-1].xyz
            axis = tuple(q - p for p, q in zip(a, b))
            length = geometry.length(axis)
            if length <= tol:
                continue
            # Distance from the olet centre to this component's axis, and how
            # far along it the foot of that perpendicular falls.
            t = sum((centre[i] - a[i]) * axis[i] for i in range(3)) / (length ** 2)
            if not (-0.01 <= t <= 1.01):
                continue
            foot = tuple(a[i] + t * axis[i] for i in range(3))
            if geometry.dist(centre, foot) > tol * 4:
                continue
            out[id(comp)] = (a, b)
            break
    return out


_RUN_AXIS_CLASSES = {"PIPE", "FLANGE", "VALVE"}


def _run_axis_at(comp: Component, at: Vec3, tol: float
                 ) -> tuple[Vec3, Vec3] | None:
    """Two points on ``comp``'s centreline through the port ``at``.

    Straight-bodied components hand back their own two ends. A fitting has to
    say which of its legs the caller is standing on: an elbow's end-to-end
    chord is the diagonal across the bend, and a tee's is its run whichever
    port you arrived at, so taking either blindly gives a direction the pipe
    never goes. Returns None when ``at`` is not on this component, or when
    the leg through it is too short to give a direction.
    """
    cls = classify(comp.type)
    eps = comp.end_points
    ends = (eps[0].xyz, eps[-1].xyz) if len(eps) >= 2 else None

    def on_run() -> tuple[Vec3, Vec3] | None:
        if ends is None or geometry.dist(*ends) <= tol:
            return None
        if min(geometry.dist(at, ends[0]), geometry.dist(at, ends[1])) > tol:
            return None
        return ends

    if cls in _RUN_AXIS_CLASSES:
        return on_run()

    if cls in ("ELBOW", "BEND"):
        # The leg the caller is on: its weld end out to the corner.
        if ends is None or not comp.centre_points:
            return None
        corner = comp.centre_points[0].xyz
        for end in ends:
            if (geometry.dist(at, end) <= tol
                    and geometry.dist(end, corner) > tol):
                return (end, corner)
        return None

    if cls in ("TEE", "CROSS"):
        run = on_run()
        if run is not None:
            return run
        # Off the branch instead: centre out to the branch port.
        if not comp.centre_points:
            return None
        centre = comp.centre_points[0].xyz
        for br in (*comp.branch1_points, *comp.branch2_points):
            if (geometry.dist(at, br.xyz) <= tol
                    and geometry.dist(centre, br.xyz) > tol):
                return (centre, br.xyz)
    return None


def _reducer_runs(doc: PcfDocument) -> dict[int, tuple[Vec3, Vec3]]:
    """For each reducer, the end points of the run it is welded into.

    An eccentric reducer's two weld ends sit on two *different* centrelines,
    offset across the run by half the difference in outside diameters. The
    chord between them is therefore tilted off the pipe axis -- and a symbol
    built on that chord has no edge parallel to the pipeline, which is the
    one thing an eccentric reducer has to show. So the axis is taken from a
    neighbour instead.

    Returns the neighbour's own end points, like ``_olet_header_points``, so
    the caller can project both: the direction between two projections is
    exactly parallel to the line drawn on the sheet, which a direction
    sampled in model space is not once the not-to-scale warp has had its way.

    Reducers weld straight onto elbows and tees often enough that those count
    too, via ``_run_axis_at`` -- but on the leg the reducer is actually on,
    never the fitting's end-to-end chord. The neighbour on the *large* end is
    preferred, since the body is drawn from that end, but either does: both
    runs are parallel.
    """
    comps = doc.real_components()
    tol = geometry.model_tolerance(doc)
    out: dict[int, tuple[Vec3, Vec3]] = {}
    for comp in comps:
        if classify(comp.type) != "REDUCER" or len(comp.end_points) < 2:
            continue
        first, last = comp.end_points[0], comp.end_points[-1]
        large_first = (first.bore or 0.0) >= (last.bore or 0.0)
        ordered = (first, last) if large_first else (last, first)
        for want in ordered:            # large end first
            hit = next((run for other in comps
                        if other is not comp
                        and (run := _run_axis_at(other, want.xyz, tol))), None)
            if hit is not None:
                out[id(comp)] = hit
                break
    return out


def _eccentric_offset_pairs(doc: PcfDocument,
                            runs: dict[int, tuple[Vec3, Vec3]],
                            ) -> list[set[tuple[float, float]]]:
    """Coordinate-value pairs the not-to-scale warp must leave alone.

    An eccentric reducer's two weld ends are on centrelines offset across the
    run by half the difference in outside diameters -- half an inch to an
    inch on the sizes these drawings carry. That is fitting geometry, not a
    leg of pipe, and the warp has no business stretching it to its minimum
    visible span: doing so bends the pipeline by seven times the real offset
    at every reducer, and leaves the reducer symbol unable to show the flat
    side that the offset *is*.

    Returns one set per axis of ``(lo, hi)`` **intervals**, rounded to match
    the warp's own quantisation. Every gap inside such an interval is left at
    true proportion, not merely a gap that spans it exactly. The old
    exact-pair rule failed on any sheet where something else sat at a
    coordinate between the reducer's two ends -- the rest of the spool
    usually does, since the reducer straddles the run centreline -- and on
    those sheets the offset was inflated to two full ``nts_min_mm`` steps.
    That is what tore the reducer symbol off the small side of its own run.
    An interval is only ever the width of one fitting's eccentricity, so
    nothing a fabricator needs to see can hide inside it.
    """
    keep: list[set[tuple[float, float]]] = [set(), set(), set()]
    for comp in doc.real_components():
        if classify(comp.type) != "REDUCER" or len(comp.end_points) < 2:
            continue
        if "ECCENTRIC" not in comp.type.upper():
            continue
        run = runs.get(id(comp))
        if run is None:
            continue
        first, last = comp.end_points[0], comp.end_points[-1]
        d = tuple(b - a for a, b in zip(first.xyz, last.xyz))
        u = geometry.normalize(tuple(q - p for p, q in zip(run[0], run[1])))
        axial = geometry.dot(d, u)
        across = tuple(d[i] - axial * u[i] for i in range(3))
        for ax in range(3):
            if abs(across[ax]) <= 1e-9:
                continue
            lo, hi = sorted((round(first.xyz[ax], 6), round(last.xyz[ax], 6)))
            if lo != hi:
                keep[ax].add((lo, hi))
    return keep


def _olet_branch_connected(doc: PcfDocument) -> set[int]:
    """Ids of olets whose outlet actually has something connected to it.

    An olet record always carries a BRANCH1-POINT, whether or not the branch
    was ever piped: it says where the outlet *faces*, not that anything is on
    it. Running the branch centreline out to that point unconditionally
    litters the sheet with long bare stubs leaving fittings that, on this
    spool, are spare or capped -- and a fabricator reads a centreline as
    "pipe continues here".

    "Connected" is any connection point of another real component landing on
    the olet's branch point, using the same tolerance as the connectivity
    graph. Components on *other* sheets do not count: this is a per-sheet
    document, and if the branch is piped elsewhere the stub is not this
    drawing's to show.
    """
    comps = doc.real_components()
    olets = [c for c in comps
             if classify(c.type) == "OLET" and c.branch1_points]
    if not olets:
        return set()
    tol = geometry.model_tolerance(doc)
    out: set[int] = set()
    for comp in olets:
        branch = comp.branch1_points[0].xyz
        for other in comps:
            if other is comp:
                continue
            if any(geometry.dist(branch, pt.xyz) <= tol
                   for pt in other.connection_points()):
                out.add(id(comp))
                break
    return out


def _assembly_planes(doc: PcfDocument, proj: Projector) -> tuple[
        dict[int, Vec3], dict[int, Vec2], set[tuple[int, int]]]:
    """Flange faces, assembly cross axes and flanged valve ports by identity.

    Resolved once for the whole document because it needs the connectivity
    graph, which the per-component symbol pass has no business rebuilding.
    """
    comps = doc.real_components()
    tol = geometry.model_tolerance(doc)
    graph = geometry.ConnectivityGraph(comps, tol)
    faces: dict[int, Vec3] = {}
    for idx, comp in enumerate(comps):
        if not looks_like_flange(comp.type, comp.description, comp.skey):
            continue
        face = flange_face(comp, comps, graph, idx, tol)
        if face is not None:
            faces[id(comp)] = face
    # Select a plane ONCE per connected inline assembly. A face-to-face
    # pair with slightly different exported axes can straddle the projection
    # tie even when each symbol by itself uses a deterministic tie breaker.
    # Do not cross a bend or bind unrelated parallel runs to one another.
    members = {}
    for i, comp in enumerate(comps):
        if (id(comp) not in faces and not _is_valve_symbol(comp)
                and classify(comp.type) not in ("GASKET", "SAFETY_DISC")):
            continue
        ends = comp.end_points
        if not 1 <= len(ends) <= 2:
            continue
        a, b = ends[0].xyz, ends[-1].xyz
        axis = geometry.normalize(geometry.sub(b, a))
        if comp.centre_points and geometry.point_segment_distance(
                comp.centre_points[0].xyz, a, b) > tol:
            continue  # angle valve: choose separately at each port
        members[i] = (a, b, axis)

    planes = {}
    seen = set()
    # Longest member supplies the most stable axis. Sorted endpoint coordinates
    # settle equal-length ties independently of PCF order and port reversal.
    def key(i):
        a, b, _ = members[i]
        return (-geometry.dist(a, b), min(a, b), max(a, b))

    for i in sorted(members, key=key):
        if i in seen:
            continue
        a, b, axis = members[i]
        run = _v2_norm(_v2_sub(proj.page(b), proj.page(a)))
        if run == (0.0, 0.0):
            continue
        across = _iso_cross_dir(proj, run)
        todo = [i]
        while todo:
            j = todo.pop()
            if j in seen or j not in members:
                continue
            other = members[j][2]
            if any(other) and abs(geometry.dot(axis, other)) < 0.999:
                continue
            seen.add(j)
            planes[id(comps[j])] = across
            todo.extend(graph.neighbours(j))
    flanged_ports = set()
    for i, comp in enumerate(comps):
        if not _is_valve_symbol(comp):
            continue
        for j in graph.neighbours(i):
            mate = comps[j]
            if id(mate) in faces:
                contact = [faces[id(mate)]]
            elif classify(mate.type) == "GASKET":
                contact = [pt.xyz for pt in mate.end_points]
            else:
                continue
            for port, end in enumerate(comp.end_points):
                if any(geometry.dist(end.xyz, pt) <= tol for pt in contact):
                    flanged_ports.add((id(comp), port))
    return faces, planes, flanged_ports


def _cap_orientations(doc: PcfDocument) -> dict[int, tuple[Vec3, Vec3]]:
    """Map id(cap) -> (welded_end_xyz, closed_end_xyz) using connectivity."""
    comps = doc.real_components()
    tol = geometry.model_tolerance(doc)
    caps = [(idx, comp) for idx, comp in enumerate(comps)
            if classify(comp.type) == "CAP" and len(comp.end_points) >= 2]
    if not caps:
        return {}
    graph = geometry.ConnectivityGraph(comps, tol)
    out: dict[int, tuple[Vec3, Vec3]] = {}
    for idx, comp in caps:
        eps = comp.end_points[:2]
        welded = _welded_end_index(eps, comps, graph, idx, tol)
        if welded is None:
            welded = 0
        out[id(comp)] = (eps[welded].xyz, eps[1 - welded].xyz)
    return out


def _draw_component(canvas: _Canvas, proj: Projector, comp: Component,
                    doc: PcfDocument,
                    flange_face_pts: dict[int, Vec3] | None = None,
                    flange_bar_mm: float = 2 * DEFAULT_OFFSET_MM,
                    olet_header_pts: dict[int, Vec3] | None = None,
                    olet_branch_connected: set[int] | None = None,
                    reducer_runs: dict[int, tuple[Vec3, Vec3]] | None = None,
                    planes: dict[int, Vec2] | None = None,
                    flanged_ports: set[tuple[int, int]] | None = None,
                    material_description: str | None = None,
                    cap_orientations: dict[int, tuple[Vec3, Vec3]] | None = None,
                    tiein_flange_style: str = "default",
                    open_flange_ids: set[int] | None = None,
                    ) -> Vec2 | None:
    desc = comp.description or material_description
    across = (planes or {}).get(id(comp))
    cls = classify(comp.type)
    eps = [proj.page(p.xyz) for p in comp.end_points]
    cps = [proj.page(p.xyz) for p in comp.centre_points]
    b1s = [proj.page(p.xyz) for p in comp.branch1_points]
    b2s = [proj.page(p.xyz) for p in comp.branch2_points]
    cos = [proj.page(p.xyz) for p in comp.co_ords]
    pps = [proj.page(p.xyz) for p in comp.port_points]

    # Flanges arrive misclassified often enough (weld-neck flanges exported
    # as COUPLING records) that the symbol dispatch trusts the description
    # too, not just the record type. Material accounting still uses
    # classify() alone, so the BOM is untouched by this.
    face_pt = (flange_face_pts or {}).get(id(comp))
    if face_pt is not None and len(eps) >= 2:
        face = proj.page(face_pt)
        face_first = _v2_len(_v2_sub(face, eps[0])) <= _v2_len(_v2_sub(face, eps[1]))
        _draw_flange(canvas, proj, eps[0], eps[1], comp, face_first, flange_bar_mm,
                     across, desc,
                     tiein_flange_style=tiein_flange_style,
                     is_open_face=bool(open_flange_ids and id(comp) in open_flange_ids))
        return _v2_mid(eps[0], eps[1])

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
            run = (olet_header_pts or {}).get(id(comp))
            header = (_v2_sub(proj.page(run[1]), proj.page(run[0]))
                      if run else None)
            connected = (olet_branch_connected is None
                         or id(comp) in olet_branch_connected)
            return _draw_olet(canvas, proj, centre, branch, header, connected)
        if centre is not None:
            canvas.circle(centre, 0.8, width=0.3)
            return centre

    elif _is_valve_symbol(comp):
        if len(eps) >= 2:
            mid = cps[0] if cps else _v2_mid(eps[0], eps[1])
            _draw_valve(canvas, proj, eps, mid, comp, across, flanged_ports, desc)
            canvas.record_distractor("valve_center", mid,
                                     valve_subtype(desc, comp.skey) or "VALVE")
            return mid

    elif cls == "FLANGE":
        # Only reached when the face could not be resolved (a single-ended
        # or point-only flange record).
        if len(eps) >= 2:
            _draw_flange(canvas, proj, eps[0], eps[1], comp, True, flange_bar_mm,
                         across, desc,
                         tiein_flange_style=tiein_flange_style,
                         is_open_face=bool(open_flange_ids and id(comp) in open_flange_ids))
            return _v2_mid(eps[0], eps[1])
        if len(eps) == 1:
            face_axis = across or _axis_screen_dirs(proj)[2]
            half = _v2_scale(face_axis, flange_bar_mm / 2)
            a, b = _v2_sub(eps[0], half), _v2_add(eps[0], half)
            canvas.line(a, b, width=0.6)
            if is_blind_flange(comp.type, desc, comp.skey):
                offset = _v2_scale(_v2_perp(face_axis), 0.9)
                canvas.line(_v2_add(a, offset), _v2_add(b, offset), width=0.6)
            return eps[0]

    elif cls == "REDUCER":
        if len(eps) >= 2:
            _draw_reducer(canvas, proj, comp, eps,
                          (reducer_runs or {}).get(id(comp)))
            if b1s:
                canvas.line(_v2_mid(eps[0], eps[1]), b1s[0], width=0.55)
            return _v2_mid(eps[0], eps[1])

    elif cls == "SAFETY_DISC":
        if len(eps) >= 2:
            mid = cps[0] if cps else _v2_mid(eps[0], eps[1])
            _draw_safety_disc(canvas, proj, eps[0], eps[1], mid, across)
            return mid
        if cos:
            canvas.circle(cos[0], 1.6, width=0.4)
            return cos[0]

    elif cls == "GASKET":
        if len(eps) >= 2:
            mid = _v2_mid(eps[0], eps[1])
            run = _v2_norm(_v2_sub(eps[1], eps[0]))
            half = _v2_scale(across or _iso_cross_dir(proj, run), 1.2)
            canvas.line(_v2_sub(mid, half), _v2_add(mid, half), width=0.25)
            return None  # gaskets are not ballooned on the face

    elif cls == "CAP":
        if eps:
            orient = (cap_orientations or {}).get(id(comp))
            if orient is not None:
                welded_2d = proj.page(orient[0])
                closed_2d = proj.page(orient[1])
                span = _v2_len(_v2_sub(closed_2d, welded_2d))
                outward = _v2_norm(_v2_sub(closed_2d, welded_2d))
                if outward == (0.0, 0.0):
                    outward = (1.0, 0.0)
                axis_into_pipe = _v2_scale(outward, -1.0)
                dome_depth = 1.5 * 0.9
                if span > dome_depth:
                    dome_base = _v2_sub(closed_2d, _v2_scale(outward, dome_depth))
                    canvas.line(welded_2d, dome_base, width=0.55)
                else:
                    dome_base = welded_2d
                _draw_cap(canvas, dome_base, axis_into_pipe)
                return closed_2d
            end = eps[0]
            axis = _v2_norm(_v2_sub(eps[0], eps[1])) if len(eps) > 1 else (1.0, 0.0)
            _draw_cap(canvas, end, axis)
            return end

    elif cls == "COUPLING":
        if len(eps) >= 2:
            # Measure the gap in the MODEL, not on the page. This used to test
            # the projected page span, which the not-to-scale warp exists to
            # inflate: a 1/16" shop-weld gap got stretched past the 3 mm
            # threshold, so the coupling escaped suppression and stamped its
            # body line and bar across the weld dot -- the "line on top of a
            # weld dot" that made every weld read the same.
            gap_in = (comp.end_points[0].distance_to(comp.end_points[1])
                      * coord_to_inch_factor(doc.units_coords))
            if gap_in <= GAP_COUPLING_MAX_INCHES and is_weld_coupling(
                    comp.type, comp.description, comp.skey):
                # Weld couplings surface through weld derivation, not as a
                # symbol -- but the run still has to read as continuous. The
                # warp can stretch a 1/16" gap to most of a centimetre, and
                # leaving it unstroked breaks the centreline at every weld.
                canvas.line(eps[0], eps[1], width=0.55)
                return None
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
            canvas.record_distractor("pipe_support", at, "pcf_support")
            return at

    elif cls == "FILTER" and len(eps) >= 2:
        family, shape = filter_symbol(comp.type, desc, comp.skey)
        return _draw_inline_filter(canvas, proj, eps, cps, family, shape)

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
        # Nothing: the continuation pass owns these points. It has to, because
        # what belongs on the sheet is the name of the NEXT DRAWING, and this
        # record knows only which pipeline carries on -- which is a different
        # thing as soon as a sheet holds more than one spool. (Unreachable
        # from render_pdf, whose component list is real_components().)
        return None

    elif cls == "WELD":
        # The weld pass owns the joint mark/sidecar. No part anchor, no BOM
        # row and no material balloon for an explicit WELD record.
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


# How much better one candidate axis must score to beat the fixed preference
# order. See _iso_cross_dir -- this is a tie band, not a float epsilon.
_ISO_CROSS_TIE_BAND = 1e-3


def _iso_cross_dir(proj: Projector, run: Vec2) -> Vec2:
    """A projected world axis to draw across ``run``, on an isometric plane.

    Screen-perpendicular bars read as flat marks pasted onto an isometric
    picture. Choosing the world axis most nearly perpendicular to the run
    instead puts the bar on an iso plane at 30 degrees, the way a flange is
    drawn by hand. Elevation is tried first so a flange on any horizontal
    run draws as an upright bar, which is the conventional reading; ties
    after that resolve in a fixed order, so the sheet is deterministic.

    The tie band has to be **wide**. Whenever a run lies along one iso axis
    -- the common case, not a corner case -- the other two are both exactly
    30 degrees off perpendicular and score identically, so the winner is
    decided entirely by the tie-break. At the old 1e-6 the two halves of a
    bolted flange pair, whose runs point at each other and differ only by
    accumulated projection noise, scored 0.866010 against 0.866041 and chose
    *different* axes: the two face bars came out 60 degrees apart and drew a
    great X across the joint. Real distinctions here are 0.866 against 0.5 or
    0, so a band of 1e-3 cannot merge two axes that are genuinely different.
    """
    dirs = _axis_screen_dirs(proj)
    best, best_score = None, 0.0
    for d in (dirs[2], dirs[0], dirs[1]):
        score = abs(d[0] * run[1] - d[1] * run[0])   # |cross| = perpendicularity
        if score > best_score + _ISO_CROSS_TIE_BAND:
            best, best_score = d, score
    if best is None:
        return _v2_perp(run)
    return best


# How far back from the gasket face the black face bar stands, in page mm.
# Two flanges bolted together are coincident in the model, so their bars
# landed on the same point and the joint drew as a *single* bar -- one
# flange, not two faces with a gasket between them. Setting each bar back by
# this much opens a black | white | black gap that reads as the gasket.
_FLANGE_GASKET_GAP_MM = 0.55


def _draw_flange(canvas: _Canvas, proj: Projector, e0: Vec2, e1: Vec2,
                 comp: Component, face_first: bool, bar_mm: float,
                 across: Vec2 | None = None,
                 description: str | None = None,
                 tiein_flange_style: str = "default",
                 is_open_face: bool = False) -> None:
    """Flange body plus one long iso-plane bar just behind the gasket face.

    The bar goes on the *flanged* end only -- the welded end is just a butt
    weld like any other and is already marked by its weld dot. It is drawn
    about twice the length of a standard dimension offset so a flanged
    connection is unmistakable at a glance on a full sheet.

    The body stops ``_FLANGE_GASKET_GAP_MM`` short of the face and the bar
    stands there, with a white knockout painted across the face itself. On a
    bolted pair -- where both faces are the same point -- that draws two black
    bars a millimetre apart with clear white between them, which is how a
    fabricator reads a gasketed joint. The knockout is unrecorded, so it never
    enters the collision geometry that label placement scores against, and it
    is narrower than the setback so it cannot eat the other half's bar.
    """
    face, back = (e0, e1) if face_first else (e1, e0)
    run = _v2_norm(_v2_sub(face, back))
    if run == (0.0, 0.0):
        run = (1.0, 0.0)
    across = across or _iso_cross_dir(proj, run)
    description = description or comp.description
    if tiein_flange_style != "default":
        if draw_styled_tiein_flange(
            canvas,
            tiein_flange_style,
            face,
            back,
            run,
            across,
            bar_mm,
            is_open_face=is_open_face,
            is_blind=is_blind_flange(comp.type, description, comp.skey),
            is_slip_on=is_slip_on_flange(description),
        ):
            return
    # A flange drawn shorter than the gap itself keeps its full body: better
    # a joint with no gasket gap than a flange with no body.
    gap = (_FLANGE_GASKET_GAP_MM
           if _v2_len(_v2_sub(face, back)) > 3 * _FLANGE_GASKET_GAP_MM else 0.0)
    bar_at = _v2_sub(face, _v2_scale(run, gap))
    canvas.line(back, bar_at, width=0.55)
    half = bar_mm / 2
    if is_slip_on_flange(description):
        half *= 1.15
    # Knock the joint clear first, so a neighbour drawn earlier through this
    # point cannot fill the gasket gap in.
    with canvas.pdf.local_context():
        canvas.pdf.set_draw_color(255, 255, 255)
        canvas.line(_v2_add(face, _v2_scale(across, half)),
                    _v2_add(face, _v2_scale(across, -half)),
                    width=_FLANGE_GASKET_GAP_MM * 0.9, record=False)
    a = _v2_add(bar_at, _v2_scale(across, half))
    b = _v2_add(bar_at, _v2_scale(across, -half))
    canvas.line(a, b, width=0.6)
    if is_blind_flange(comp.type, description, comp.skey):
        # Blind: nothing passes, so double the face bar.
        offset = _v2_scale(run, -0.9)
        canvas.line(_v2_add(a, offset), _v2_add(b, offset), width=0.6)


def _draw_valve(canvas: _Canvas, proj: Projector, eps: list[Vec2],
                mid: Vec2, comp: Component, across: Vec2 | None = None,
                flanged_ports: set[tuple[int, int]] | None = None,
                description: str | None = None) -> None:
    # The triangle bases are mating faces, not screen perpendiculars. Inset
    # flanged ends so the gasket knockout cannot erase the valve face if the
    # adjoining flange happens to come later in the file.
    ends = comp.end_points
    for i, end in enumerate(eps[:4]):
        axis = _v2_norm(_v2_sub(mid, end))
        face_axis = across or _iso_cross_dir(proj, axis)
        if ((ends[i].connection_type or "").upper() == "FL"
                or (flanged_ports and (id(comp), i) in flanged_ports)):
            inset = min(_FLANGE_GASKET_GAP_MM, _v2_len(_v2_sub(mid, end)) / 3)
            end = _v2_add(end, _v2_scale(axis, inset))
        half = _v2_scale(face_axis, 2.5)
        a = _v2_add(end, half)
        b = _v2_sub(end, half)
        canvas.polyline([a, mid, b, a], width=0.4)
    description = description or comp.description
    subtype = valve_subtype(description, comp.skey)
    axis = _v2_norm(_v2_sub(eps[1], eps[0]))
    perp = across or _iso_cross_dir(proj, axis)
    up = perp if perp[1] <= 0 else _v2_scale(perp, -1.0)

    def local(a, b, center=mid):
        return _v2_add(center, _v2_add(_v2_scale(axis, a), _v2_scale(up, b)))

    if subtype == "BALL":
        with canvas.pdf.local_context():
            canvas.pdf.set_fill_color(255, 255, 255)
            canvas.circle(mid, 1.1, width=0.35, fill=True)
    elif subtype == "GLOBE":
        canvas.dot(mid, r=1.0)
    elif subtype == "CHECK":
        # This reads as a check mark, not a flow arrow. Neither an SKEY nor
        # the ordering of the PCF endpoints establishes flow direction.
        tip = local(0, 2.2)
        canvas.line(mid, tip, width=0.35)
        canvas.dot(tip, r=0.5)
    elif subtype == "BUTTERFLY":
        canvas.line(local(0, 1.8), local(0, -1.8), width=0.7)
    elif subtype == "PLUG":
        canvas.polyline([local(-1.1, -1.1), local(1.1, -1.1),
                         local(1.1, 1.1), local(-1.1, 1.1)],
                        width=0.35, close=True)
    elif subtype == "RELIEF":
        # VR/AR mean relief OR vent. "PSV" would overstate that evidence.
        canvas.text(local(0, 2.9), "RV", size=5.0)
    elif subtype == "PRESSURE_REDUCING":
        canvas.text(local(0, 3.0), "PR", size=5.0)
    elif subtype == "DIAPHRAGM":
        canvas.polyline([local(-1.7, 1.5), local(-0.9, 2.2), local(0, 2.5),
                         local(0.9, 2.2), local(1.7, 1.5)], width=0.4)
    elif subtype == "NEEDLE":
        canvas.polyline([local(-0.9, 2.2), mid, local(0.9, 2.2)], width=0.4)
    elif subtype == "COCK":
        canvas.line(mid, local(1.5, 1.9), width=0.4)
    elif subtype == "SLIDE":
        canvas.polyline([local(-1.2, 1.8), local(-1.2, 0.3),
                         local(1.2, 0.3), local(1.2, 1.8)], width=0.4)

    operator = valve_operator(description, comp.skey)
    spindle = _FLAT_DIRECTIONS.get((comp.get("SPINDLE-DIRECTION") or "").strip().upper())
    if spindle:
        # Unit orientation vectors must not be distorted by the model's NTS
        # warp. They simply index the signed isometric basis.
        idx = next(i for i, n in enumerate(spindle) if n)
        up = _v2_scale(_axis_screen_dirs(proj)[idx], spindle[idx])
    if operator:
        base = local(0, 3.9)
        canvas.line(mid, base, width=0.38)
        if operator == "CONTROL":
            canvas.circle(base, 1.2, width=0.35)
        elif operator in ("SQUARE", "MOTOR"):
            canvas.polyline([local(-1.35, -1.25, base), local(1.35, -1.25, base),
                             local(1.35, 1.25, base), local(-1.35, 1.25, base)],
                            width=0.35, close=True)
            if operator == "MOTOR":
                canvas.text((base[0], base[1] + 0.45), "M", size=4.2)
        elif operator == "HAND":
            canvas.line(local(-1.7, 0.0, base), local(1.7, 0.0, base), width=0.55)
            canvas.line(local(-1.25, 0.55, base), local(1.25, 0.55, base), width=0.3)
        elif operator == "PNEUMATIC":
            canvas.polyline([local(-1.6, 0.0, base), local(-0.85, 1.05, base),
                             local(0, 1.35, base), local(0.85, 1.05, base),
                             local(1.6, 0.0, base)], width=0.35, close=True)
        else:
            canvas.line(base, local(1.9, 0.7, base), width=0.45)
    elif subtype == "GATE":
        # Distinguish catalog gate from the neutral/basic bow tie. This
        # stem alone does not assert a handwheel or an actuator type.
        canvas.line(mid, local(0, 2.8), width=0.42)


_FLAT_DIRECTIONS: dict[str, Vec3] = {
    "UP": (0, 0, 1), "DOWN": (0, 0, -1),
    "NORTH": (0, 1, 0), "SOUTH": (0, -1, 0),
    "EAST": (1, 0, 0), "WEST": (-1, 0, 0),
}


def _reducer_flat_offset(comp: Component, big: Point, small: Point,
                         run: tuple[Vec3, Vec3] | None) -> Vec3:
    """Which way the flat of an eccentric reducer faces, in model space.

    Measured, not taken on trust: the small end's centreline is offset across
    the run *towards the flat*, by half the difference in outside diameters.
    The two sizes and the two centrelines are the whole rule, so it is read
    off the geometry rather than from FLAT-DIRECTION -- which only ever names
    a world axis, so it cannot describe a rolled run, and is missing from
    plenty of exports.

    FLAT-DIRECTION remains the fallback, for exports that put both weld ends
    on one centreline and leave the eccentricity implied.
    """
    if run is not None:
        d = tuple(s - b for b, s in zip(big.xyz, small.xyz))
        u = geometry.normalize(tuple(q - p for p, q in zip(run[0], run[1])))
        across = tuple(d[i] - geometry.dot(d, u) * u[i] for i in range(3))
        # 1% of the chord: a real eccentric offset is inches against a body of
        # inches, so anything smaller means the export did not model one.
        if geometry.length(across) > 0.01 * max(geometry.length(d), 1e-9):
            return across
    return _FLAT_DIRECTIONS.get((comp.get("FLAT-DIRECTION") or "").upper(),
                                (0, 0, -1))


def _draw_reducer(canvas: _Canvas, proj: Projector, comp: Component,
                  eps: list[Vec2], run: tuple[Vec3, Vec3] | None = None) -> None:
    """Trapezoid spanning the reducer's own two weld ends, on an iso plane.

    **Both ends of the body sit on the reducer's own projected weld points.**
    The body used to be built out along a neighbour's run axis to a point
    ``big + axis * reach`` -- the small end dropped onto that axis -- so
    whenever the small end was genuinely off the axis the symbol's tip landed
    somewhere the pipeline was not, and the fitting drew as a thin wedge
    floating clear of the run it reduces. That is the bad assumption: the
    neighbour's axis says which way the pipeline *points*, and nothing about
    where this fitting *ends*.

    ``run`` still decides the direction the body is squared to, because the
    chord between the two ends will not do: on an eccentric it leans across
    the run by the centreline offset, and end faces square to that chord lean
    with it -- which is how these came out as rhomboids lying across the pipe.

    The cross direction is a **projected world axis**, the way a flange bar is
    (`_iso_cross_dir`), never a screen perpendicular. A screen perpendicular
    lies on no isometric plane, so the fitting read as a flat mark pasted onto
    the picture. On an eccentric it is the projection of the measured flat
    direction itself, so a reducer that is flat on the bottom draws with its
    flat on the elevation plane and its taper on top -- which is the whole
    thing an eccentric reducer exists to show.

    The flat side is **schematic**, like every other symbol on the sheet: one
    edge parallel to the run with both ends on it, and the small end hugging
    it so only the far side slopes. It is not the offset drawn to scale --
    at true proportion a 1" offset is a third of a millimetre on the page and
    the fitting would read as concentric. Which side it falls on *is* taken
    from the model (see ``_reducer_flat_offset``). The centreline offset
    itself stays at true proportion; ``_eccentric_offset_pairs`` keeps the
    not-to-scale warp from inflating it into a dog-leg.
    """
    pts = comp.end_points
    large_first = (pts[0].bore or 0.0) >= (pts[-1].bore or 0.0)
    big_pt, small_pt = (pts[0], pts[-1]) if large_first else (pts[-1], pts[0])
    big, small = (eps[0], eps[1]) if large_first else (eps[1], eps[0])
    half_big, half_small = 1.9, 0.9

    axis = (0.0, 0.0)
    if run is not None:
        axis = _v2_norm(_v2_sub(proj.page(run[1]), proj.page(run[0])))
        if axis != (0.0, 0.0):
            towards = _v2_sub(small, big)
            if axis[0] * towards[0] + axis[1] * towards[1] < 0:
                axis = _v2_scale(axis, -1.0)
    if axis == (0.0, 0.0):
        axis = _v2_norm(_v2_sub(small, big))
    if axis == (0.0, 0.0):
        return

    if "ECCENTRIC" in comp.type.upper():
        offset = _reducer_flat_offset(comp, big_pt, small_pt, run)
        across = _v2_norm(_v2_sub(proj.raw(offset), proj.raw((0, 0, 0))))
        step = _step_across(_v2_sub(small, big), axis, across)
        if across != (0.0, 0.0) and step is not None:
            # How far the centreline moves across the run *on the page*. The
            # body has to be at least that deep or the small end falls off
            # the bottom of it -- which drew the two long edges crossing in a
            # bowtie. Growing the big end by exactly the step is also what
            # makes the flat come out parallel to the run: on a real fitting
            # the offset *is* half the difference in diameters.
            # `across` already points at the flat, so the flat is always +1.
            half_big = max(half_big, half_small + max(step, 0.0))
    else:
        across = _iso_cross_dir(proj, axis)

    if across == (0.0, 0.0):
        across = _iso_cross_dir(proj, axis)

    canvas.polyline([
        _v2_add(big, _v2_scale(across, half_big)),
        _v2_add(small, _v2_scale(across, half_small)),
        _v2_add(small, _v2_scale(across, -half_small)),
        _v2_add(big, _v2_scale(across, -half_big)),
    ], width=0.4, close=True)


def _step_across(chord: Vec2, axis: Vec2, across: Vec2) -> float | None:
    """The ``across`` component of ``chord``, in page mm.

    Solves ``chord = a*axis + b*across`` for ``b``. ``axis`` and ``across``
    are both projected *world* axes and so are not perpendicular on the page
    -- a dot product would give the wrong answer.
    """
    det = axis[0] * across[1] - axis[1] * across[0]
    if abs(det) < 1e-6:
        return None
    return (axis[0] * chord[1] - axis[1] * chord[0]) / det


def _draw_safety_disc(
    canvas: _Canvas,
    proj: Projector,
    e0: Vec2,
    e1: Vec2,
    mid: Vec2,
    across: Vec2 | None = None,
) -> None:
    """Rupture / safety disc (SKEY RD): holder bars with central burst diaphragm."""
    run = _v2_norm(_v2_sub(e1, e0))
    if run == (0.0, 0.0):
        run = (1.0, 0.0)
    cross = across or _iso_cross_dir(proj, run)
    span = _v2_len(_v2_sub(e1, e0))
    gap = min(1.0, span * 0.35) if span > 0.4 else 0.7
    left = _v2_sub(mid, _v2_scale(run, gap))
    right = _v2_add(mid, _v2_scale(run, gap))
    if span > gap * 2.0 + 0.1:
        canvas.line(e0, left, width=0.55)
        canvas.line(right, e1, width=0.55)
    half = _v2_scale(cross, 2.3)
    # Two parallel disc-holder bars flanking the rupture diaphragm
    canvas.line(_v2_sub(left, half), _v2_add(left, half), width=0.55)
    canvas.line(_v2_sub(right, half), _v2_add(right, half), width=0.55)
    # Crossed rupture-disc diaphragm symbol between the holder bars
    diag_half = _v2_scale(cross, 1.5)
    canvas.line(_v2_sub(left, diag_half), _v2_add(right, diag_half), width=0.4)
    canvas.line(_v2_add(left, diag_half), _v2_sub(right, diag_half), width=0.4)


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


def _draw_inline_filter(canvas: _Canvas, proj: Projector, ends: list[Vec2],
                        centers: list[Vec2], family: str, shape: str) -> Vec2:
    """Trap, filter and Y-strainer schematics with the real connected path."""
    a, b = ends[:2]
    path = [a, *centers, b] if shape in ("ANGLE", "OFFSET", "RETURN") else [a, b]
    spans = list(zip(path, path[1:]))
    start, end = max(spans, key=lambda pair: _v2_len(_v2_sub(pair[1], pair[0])))
    mid = _v2_mid(start, end)
    axis = _v2_norm(_v2_sub(end, start))
    if axis == (0.0, 0.0):
        canvas.circle(mid, 1.4, width=0.4)
        return mid
    across = _iso_cross_dir(proj, axis)
    if across[1] < 0:
        across = _v2_scale(across, -1.0)
    length = min(3.0, _v2_len(_v2_sub(end, start)) * 0.4)

    def local(along, cross):
        return _v2_add(mid, _v2_add(_v2_scale(axis, along), _v2_scale(across, cross)))

    # Connect actual pipe ends via any supplied corners. Neither a filter
    # screen nor the Y cleanout is a third port or a flow-direction arrow.
    for p, q in spans:
        if (p, q) == (start, end) and shape != "Y":
            canvas.line(p, local(-length, 0), width=0.48)
            canvas.line(local(length, 0), q, width=0.48)
        else:
            canvas.line(p, q, width=0.48)

    if family == "TRAP":
        capsule = [(-1, 0), (-0.62, -1.7), (0.62, -1.7), (1, 0),
                   (0.62, 1.7), (-0.62, 1.7)]
        canvas.polyline([local(along * length, cross) for along, cross in capsule],
                        width=0.43, close=True)
        canvas.line(local(-length * 0.52, 0.45), local(length * 0.52, 0.45), width=0.32)
    elif shape == "Y":
        # Local cleanout representation; placement does not assert plant
        # orientation if none was supplied.
        canvas.polyline([local(-length * 0.45, 0), local(length * 0.32, 2.8),
                         local(length, 2.8), local(length * 0.32, 0)], width=0.43)
    else:
        canvas.polyline([local(-length, 0), local(0, -2.05), local(length, 0),
                         local(0, 2.05)], width=0.43, close=True)
        canvas.line(local(-length * 0.32, -1.35), local(length * 0.32, 1.35), width=0.32)
    return mid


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
_DIM_FONT = _SHEET_FONT

# Arrowhead: length tip-to-base and half the width across the barbs.
_ARROW_MM = 1.4
_ARROW_HALF_MM = 0.45
# A dimension line has to be at least four arrowheads long before both arrows
# will fit between its goalposts and still read as a double arrow. Under that
# the arrows go outside, opposing each other -- style "outside".
_MIN_ARROWS_INSIDE_MM = 4 * _ARROW_MM
# Clear space each side of a value that breaks the dimension line.
_DIM_TEXT_GAP_MM = 0.9
# How far a leadered value stands off the thing it points at.
_DIM_LEADER_MM = 4.0
# How far the arrow tails reach past the goalposts in the "outside" style.
_OUTSIDE_TAIL_MM = 3.6

# Whether an offset leg counts as "spanned" is decided on the page, not in
# the model: a leg must draw at least this many mm AND be more than a
# modelling artifact in the world. Judging it against the model diagonal (as
# the readability threshold for whole dimensions does) made offset boxes
# vanish on large spools -- a 3" roll in a 40' line is under 1% of the
# diagonal, so the box collapsed and the callout degenerated into a single
# skewed line. Page-space is the honest test, and it accounts for the
# not-to-scale warp, which stretches exactly those short legs into view.
_MIN_LEG_MM = 1.5
_MIN_LEG_INCH = 0.25


def _axis_screen_dirs(proj: Projector) -> tuple[Vec2, Vec2, Vec2]:
    """Screen-space unit direction of each world axis (+X, +Y, +Z).

    Constant for a given projector once oriented, so the result is cached on
    it -- this sits inside the per-candidate planning loop. set_skew() drops
    the cache, being the one thing that moves the axes after init.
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
    # Reject remote segments before the more expensive orientation math.
    # Keep the same 0.3 mm margin used by the near-collinearity test.
    if (max(a[0], b[0]) + 0.3 < min(c[0], d[0])
            or max(c[0], d[0]) + 0.3 < min(a[0], b[0])
            or max(a[1], b[1]) + 0.3 < min(c[1], d[1])
            or max(c[1], d[1]) + 0.3 < min(a[1], b[1])):
        return False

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
    if (max(p[0], q[0]) < bx - 0.3 or min(p[0], q[0]) > bx + bw + 0.3
            or max(p[1], q[1]) < by - 0.3 or min(p[1], q[1]) > by + bh + 0.3):
        return False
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


def _iso_text_frame(run: Vec2, offset: Vec2) -> tuple[Vec2, Vec2]:
    """Baseline and glyph-rise directions for text on a callout's own plane.

    A dimension's plane is spanned by the run it measures and the direction
    its goalposts are offset along -- both projected world axes -- so text
    belongs on that plane too, sheared onto it rather than merely rotated to
    the dimension line's angle. Rotated text keeps its glyphs square to the
    baseline and reads as a flat label pasted onto an isometric picture.

    Two orientations lie on any plane and only they: ``(along, up)`` and its
    negation -- anything else mirrors the letters. The one whose baseline
    reads left to right wins, and a dimension drawn dead vertical reads
    bottom to top, which is the same rule the trade applies to a plain
    orthographic vertical dimension.
    """
    along = run
    if run[0] < -1e-9 or (abs(run[0]) <= 1e-9 and run[1] > 0):
        along = _v2_scale(run, -1.0)
    up = offset
    # Positive determinant, i.e. cross(up, along) > 0, is what keeps the
    # glyphs the right way round rather than mirrored.
    if up[0] * along[1] - up[1] * along[0] <= 0:
        up = _v2_scale(offset, -1.0)
    return along, up


def _skew_text_box(baseline: Vec2, width: float, cap: float, along: Vec2,
                   up: Vec2) -> tuple[float, float, float, float]:
    """Upright bounding box of text drawn on an isometric plane."""
    corners = [
        _v2_add(baseline, _v2_add(_v2_scale(along, du), _v2_scale(up, dv)))
        for du in (-width / 2, width / 2) for dv in (0.0, cap)
    ]
    xs = [p[0] for p in corners]
    ys = [p[1] for p in corners]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def _plan_dim_geometry(canvas: _Canvas, a: Vec2, b: Vec2, direction: Vec2,
                       offset_mm: float, text: str) -> dict:
    """Geometry for one dimension pushed off the measured segment along
    ``direction`` (a projected world-axis unit vector).

    The value is placed in one of the three ways the trade draws it, chosen
    by how much room the dimension has between its goalposts:

    ``inline``
        The text **breaks the dimension line** and sits in the gap, arrows
        pointing outwards at each end. The default whenever the span can
        carry the text and still leave an arrow's worth of line each side.

    ``leader``
        The line is drawn full length with both arrows, and the text stands
        off it with a **leader back to the middle of the double arrow**.
        Used when breaking the line would leave stubs too short to read as
        a dimension.

    ``outside``
        Below four arrowheads of span there is no room for arrows between
        the goalposts at all, so the two arrows go **outside them, opposing
        each other**, and the text is leadered off the base of one. This is
        the standard treatment of a short dimension and it is common on a
        fabrication iso: nipples, weld gaps and reducer offsets all land
        here.

    In every case the text lies on the isometric plane the goalposts define
    (see ``_iso_text_frame``), not flat on the page.
    """
    off = _v2_scale(direction, offset_mm)
    da, db = _v2_add(a, off), _v2_add(b, off)
    gap, over = _v2_scale(direction, 0.8), _v2_scale(direction, 1.2)
    ext = [(_v2_add(a, gap), _v2_add(da, over)),
           (_v2_add(b, gap), _v2_add(db, over))]
    axis = _v2_norm(_v2_sub(db, da))
    span = _v2_len(_v2_sub(db, da))
    mid = _v2_mid(da, db)
    back = _v2_scale(axis, -1.0)
    along, up = _iso_text_frame(axis, direction)
    font = _DIM_FONT * canvas.dimension_font_scale
    cap = _cap_height_mm(font)
    canvas.pdf.set_font("Helvetica", size=font)
    tw = canvas.pdf.get_string_width(text)
    stand_off = _v2_scale(direction, _DIM_LEADER_MM + cap / 2)

    leader: Vec2 | None = None
    if span < _MIN_ARROWS_INSIDE_MM:
        style = "outside"
        tail_a = _v2_add(da, _v2_scale(back, _OUTSIDE_TAIL_MM))
        tail_b = _v2_add(db, _v2_scale(axis, _OUTSIDE_TAIL_MM))
        segs = [(tail_a, da), (db, tail_b)]
        if span > 0.25:
            segs.append((da, db))
        arrows = [(da, back), (db, axis)]
        leader = tail_a
        centre = _v2_add(tail_a, stand_off)
    elif (canvas.dimension_style == "auto"
          and span >= tw + 2 * (_ARROW_MM * 1.6 + _DIM_TEXT_GAP_MM)):
        style = "inline"
        half = _v2_scale(axis, tw / 2 + _DIM_TEXT_GAP_MM)
        segs = [(da, _v2_sub(mid, half)), (_v2_add(mid, half), db)]
        arrows = [(da, axis), (db, back)]
        centre = mid
    else:
        style = "leader"
        segs = [(da, db)]
        arrows = [(da, axis), (db, back)]
        leader = mid
        centre = _v2_add(mid, stand_off)

    baseline = _v2_sub(centre, _v2_scale(up, cap / 2))
    text_box = _skew_text_box(baseline, tw, cap, along, up)
    return {"da": da, "db": db, "axis": axis, "ext": ext, "style": style,
            "segs": segs, "arrows": arrows, "leader": leader,
            "text_centre": centre, "baseline": baseline, "along": along,
            "up": up, "text": text, "text_box": text_box,
            "direction": direction}


def _dim_leader_edge(geom: dict) -> Vec2 | None:
    """Where a leadered dimension's line leaves its text box."""
    if geom["leader"] is None:
        return None
    _bx, _by, bw, bh = geom["text_box"]
    return _box_edge_toward(geom["text_centre"], geom["leader"],
                            bw + 0.8, bh + 0.8)


def _score_dim_geometry(canvas: _Canvas, geom: dict, away: Vec2) -> float:
    """Collision cost of a candidate placement (lower is better)."""
    score = 0.0
    edge = _dim_leader_edge(geom)
    for seg in canvas.segments:
        for p, q in geom["segs"]:
            if _segs_cross(p, q, seg[0], seg[1]):
                score += 3.0
        if _seg_hits_box(seg[0], seg[1], geom["text_box"]):
            score += 16.0
        for e in geom["ext"]:
            if _segs_cross(e[0], e[1], seg[0], seg[1]):
                score += 1.0
        if edge is not None and _segs_cross(edge, geom["leader"], seg[0], seg[1]):
            score += 1.0
    # Goalposts can share a boundary but must not score through the next value.
    for p, q in canvas.dim_extensions:
        if _seg_hits_box(p, q, geom["text_box"]):
            score += 16.0
    strokes = geom["segs"] + geom["ext"]
    if edge is not None:
        strokes = strokes + [(edge, geom["leader"])]
    for box in canvas.label_boxes + canvas.weld_boxes:
        if _boxes_overlap(geom["text_box"], box, 0.5):
            score += 35.0
        if any(_seg_hits_box(p, q, box) for p, q in strokes):
            score += 12.0
    if canvas.bounds is not None:
        bx, by, bw, bh = canvas.bounds
        tx, ty, tw, th = geom["text_box"]
        if tx < bx or ty < by or tx + tw > bx + bw or ty + th > by + bh:
            score += 100.0
        if any(not (bx <= x <= bx+bw and by <= y <= by+bh)
               for stroke in strokes for x, y in stroke):
            score += 80.0
    # Everything else equal, push towards the open side of the sheet.
    score -= 0.5 * (geom["direction"][0] * away[0] + geom["direction"][1] * away[1])
    return score


def _plan_best_dim(canvas: _Canvas, proj: Projector, p3a: Vec3, p3b: Vec3,
                   text: str, offset_mm: float, span_axes: list[int],
                   draw_centre: Vec2, *, auto: bool = False) -> tuple[dict | None, float]:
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
    # Only automatic, default-offset dimensions may move out to another
    # lane. A manual or non-default sidecar offset remains authoritative.
    adaptive = auto and offset_mm == DEFAULT_OFFSET_MM
    lanes = (offset_mm + 3.0, offset_mm + 8.0, offset_mm) if adaptive else (offset_mm,)
    track = None
    if adaptive:
        for p, q, direction, lane in reversed(canvas.dim_tracks):
            if min(_v2_len(_v2_sub(x, y)) for x in (a, b) for y in (p, q)) > 0.1:
                continue
            other = _v2_norm(_v2_sub(q, p))
            if abs(other[0]*screen_axis[1] - other[1]*screen_axis[0]) < 0.001:
                track = (direction, lane)
                break
    for rank, lane in enumerate(lanes):
        for direction in cands:
            geom = _plan_dim_geometry(canvas, a, b, direction, lane, text)
            score = _score_dim_geometry(canvas, geom, away) + 0.75 * rank
            if track and (direction, lane) != track:
                score += 4.0
            if best is None or score < best_score:
                best, best_score = geom, score
                geom["track"] = (a, b, direction, lane)
        # Even the best possible outward bias cannot improve this layout.
        if best is not None and best_score < 0.75 * (rank + 1) - 0.5:
            break
    return best, best_score


def _render_dim(canvas: _Canvas, geom: dict) -> None:
    if "track" in geom:
        canvas.dim_tracks.append(geom["track"])
    canvas.dim_extensions.extend(geom["ext"])
    for e in geom["ext"]:
        canvas.line(e[0], e[1], width=0.15, record=False)
    for p, q in geom["segs"]:
        canvas.line(p, q, width=0.2)  # recorded: later dims avoid it
    for tip, direction in geom["arrows"]:
        _draw_arrowhead(canvas, tip, direction)
        canvas.record_distractor("dim_arrow", tip, "iso_dim")
    edge = _dim_leader_edge(geom)
    if edge is not None and _v2_len(_v2_sub(geom["leader"], edge)) > 0.6:
        canvas.line(edge, geom["leader"], width=0.15)
    canvas.iso_text(geom["baseline"], geom["text"],
                    _DIM_FONT * canvas.dimension_font_scale,
                    geom["along"], geom["up"])
    canvas.label_boxes.append(geom["text_box"])


def _span_axes(proj: Projector, p_from: Vec3, delta: Vec3,
               inch_factor: float) -> list[int]:
    """World axes this dimension genuinely travels along.

    An axis counts when its leg is both a real distance in the model (past
    the modelled-root-gap floor) and long enough on the page to be drawn and
    labelled. The page test uses the projector as-is, so the not-to-scale
    warp is included -- it stretches short legs to at least nts_min_mm, which
    is exactly when an offset box becomes worth drawing.
    """
    base = proj.page(p_from)
    axes: list[int] = []
    for i in range(3):
        if abs(delta[i]) * inch_factor < _MIN_LEG_INCH:
            continue
        leg_end = list(p_from)
        leg_end[i] += delta[i]
        if _v2_len(_v2_sub(proj.page(tuple(leg_end)), base)) >= _MIN_LEG_MM:
            axes.append(i)
    return axes


_OLET_HALF_MM = 1.9     # along the header: half the fitting's footprint
_OLET_RISE_MM = 1.7     # along the branch: how far it stands off the header
_OLET_BASE_MM = 0.9     # clearance from the header centreline (the weld dot)


def _olet_header_axis(proj: Projector, outward: Vec2, header: Vec2 | None) -> Vec2:
    along = _v2_norm(header) if header else (0.0, 0.0)
    return _iso_cross_dir(proj, outward) if along == (0.0, 0.0) else along


def _olet_outlet_weld_frames(welds: list[Weld], comps: list[tuple[Component, str]],
                        anchors: dict[int, Vec2], headers: dict[int, tuple[Vec3, Vec3]],
                        proj: Projector, tolerance: float
                        ) -> dict[int, tuple[Vec2, Vec2, Vec2]]:
    """Pair a unique modeled weld joint and olet outlet within each line.

    The frame is (drawn outer face, outward branch direction, header direction).
    Pair in model space; crossing or coincident marks in page space must never
    be used to infer topology. Competing joints or outlets remain unmodified.
    """
    outlets = {}
    for i, (comp, line) in enumerate(comps):
        if (i in anchors and classify(comp.type) == "OLET"
                and comp.branch1_points and comp.centre_points):
            root = comp.centre_points[0].xyz
            branch = comp.branch1_points[0].xyz
            out = _v2_norm(_v2_sub(proj.page(branch), proj.page(root)))
            if out == (0.0, 0.0):
                continue
            run = headers.get(id(comp))
            header = _v2_sub(proj.page(run[1]), proj.page(run[0])) if run else None
            outlets[i] = (line, branch, (anchors[i], out, _olet_header_axis(proj, out, header)))

    by_outlet: dict[int, list[Weld]] = {}
    for weld in welds:
        if weld.source == "set-on" or weld.joint not in ("SW", "BW", "FW"):
            continue
        matches = [i for i, (line, branch, _frame) in outlets.items()
                   if line == weld.pipeline and geometry.dist(weld.xyz, branch) <= tolerance]
        if len(matches) == 1:
            by_outlet.setdefault(matches[0], []).append(weld)
    return {matched[0].number: outlets[i][2]
            for i, matched in by_outlet.items() if len(matched) == 1}


def _draw_olet(canvas: _Canvas, proj: Projector, centre: Vec2, branch: Vec2,
               header: Vec2 | None, branch_connected: bool = True) -> Vec2:
    """A weldolet/sockolet/thredolet: a boss sitting on the header.

    Drawn as a rectangle **tangent to the pipeline** -- long edges parallel
    to the header run, standing off it towards the branch -- which on an
    isometric comes out as a skewed parallelogram. The branch centreline
    starts at the fitting's outer face, not at the header centreline, so the
    olet reads as a fitting welded onto the pipe rather than as a bare stub.

    ``branch_connected`` says whether anything is actually piped off the
    outlet (see ``_olet_branch_connected``). When nothing is, the boss is
    drawn on its own and the centreline is suppressed: the branch point still
    orients the fitting, but a centreline reaching out to it would promise a
    run that this spool does not have.

    Previously this was a 0.55 mm stub line plus a 0.8 mm open circle at the
    root -- and the weld pass stamps a 0.9 mm *filled* dot at that same
    point, so the circle was completely buried and the sheet showed nothing
    but a centreline leaving a dot.

    ``header`` is the page-space vector of the run the olet sits on. Without
    it (nothing found under the centre) we fall back to the iso axis most
    square to the branch, which is the header direction whenever the branch
    is perpendicular to the run -- the normal case.
    """
    out = _v2_norm(_v2_sub(branch, centre))
    if out == (0.0, 0.0):
        canvas.circle(centre, 0.8, width=0.3)
        return centre
    along = _olet_header_axis(proj, out, header)

    # Stand the boss clear of the weld dot at its root: the weld pass stamps
    # a 0.9 mm filled dot on the header centreline here, and a box sharing
    # that edge is half swallowed by it.
    # On a small to-scale branch, leave real projected space to the joint
    # rather than drawing the fixed schematic boss beyond its outlet.
    depth = _OLET_BASE_MM + _OLET_RISE_MM
    fraction = min(1.0, .72 * _v2_len(_v2_sub(branch, centre)) / depth) if branch_connected else 1.0
    base = _v2_add(centre, _v2_scale(out, _OLET_BASE_MM * fraction))
    half = _v2_scale(along, _OLET_HALF_MM)
    rise = _v2_scale(out, _OLET_RISE_MM * fraction)
    root_a, root_b = _v2_add(base, half), _v2_sub(base, half)
    top_a, top_b = _v2_add(root_a, rise), _v2_add(root_b, rise)
    canvas.polyline([root_a, top_a, top_b, root_b], width=0.45, close=True)
    # Branch leaves the outer face of the fitting -- but only if there is a
    # branch to leave for.
    face = _v2_add(base, rise)
    if branch_connected:
        canvas.line(face, branch, width=0.55)
    return face


_SW_SPINE_MM = 2.6      # across the run: the socket shoulder
_SW_ARM_MM = 1.3        # along the run: the socket depth


def _weld_run_axis(weld: Weld, comps: list[tuple[Component, str]],
                   proj: Projector, tol: float) -> Vec2 | None:
    """Unit 2D page direction of the piping centerline passing through ``weld``."""
    wpt = weld.xyz
    near_tol = tol * 4.0
    best: tuple[int, float, Vec2] | None = None
    for comp, _ref in comps:
        cls = classify(comp.type)
        if cls in ("WELD", "BOLT", "GASKET", "SUPPORT", "MESSAGE", "CONNECTION"):
            continue
        eps = [p.xyz for p in comp.end_points]
        cps = [p.xyz for p in comp.centre_points]
        b1s = [p.xyz for p in comp.branch1_points]
        segs: list[tuple[Vec3, Vec3]] = []
        if cls == "ELBOW" and len(eps) >= 2 and cps:
            segs.append((eps[0], cps[0]))
            segs.append((eps[1], cps[0]))
        elif cls == "TEE":
            if len(eps) >= 2:
                segs.append((eps[0], eps[1]))
            centre = cps[0] if cps else (geometry.midpoint(eps[0], eps[1]) if len(eps) >= 2 else None)
            if centre is not None:
                for br in b1s:
                    segs.append((centre, br))
        elif len(eps) >= 2:
            segs.append((eps[0], eps[1]))
        elif cps and b1s:
            segs.append((cps[0], b1s[0]))

        # Prefer PIPE segments (rank 0) over fittings (rank 1)
        rank = 0 if cls == "PIPE" else 1
        for a, b in segs:
            if geometry.dist(a, wpt) <= near_tol:
                pa, pb = proj.page(a), proj.page(b)
            elif geometry.dist(b, wpt) <= near_tol:
                pa, pb = proj.page(b), proj.page(a)
            else:
                continue
            v = _v2_sub(pb, pa)
            vlen = _v2_len(v)
            if vlen < 1.0:
                continue
            unit = (v[0] / vlen, v[1] / vlen)
            cand = (rank, -vlen, unit)
            if best is None or cand < best:
                best = cand
    return best[2] if best is not None else None


def _draw_weld_symbol(canvas: _Canvas, proj: Projector, weld: Weld,
                      dot: Vec2, *, outlet_axes: tuple[Vec2, Vec2] | None = None,
                      style: str = "default",
                      sw_style: str = "classic",
                      run_along: Vec2 | None = None,
                      ink: tuple[int, int, int] = (0, 0, 0)) -> None:
    """The symbol for one weld, chosen by joint type and optional mark style.

    A butt weld is a filled dot -- the whole joint is the circumference, and
    that is what a fabricator expects. A **socket** weld is not: the pipe,
    nipple or swage is inserted into a socket and filleted at the shoulder,
    and the convention is a square bracket sitting at the joint, opening
    towards the inserted member. Everything used to draw as the same dot, so
    the two joint types were indistinguishable on the sheet even though the
    weld table counted them separately.

    Drawn with ``record=False``: weld symbols are small and sit on the run,
    and letting them into ``canvas.segments`` would start perturbing
    dimension placement on drawings that are otherwise unchanged.
    """
    if weld.joint == "SW" and sw_style != "classic":
        along: Vec2 | None = None
        across: Vec2 | None = None
        if outlet_axes is not None:
            along, across = outlet_axes
        elif weld.insert_toward is not None:
            cand = _v2_norm(_v2_sub(proj.page(weld.insert_toward), dot))
            if cand != (0.0, 0.0):
                along = cand
                across = _iso_cross_dir(proj, along)
        if along is None and run_along is not None:
            along = run_along
            across = _iso_cross_dir(proj, along)
        if along is None:
            along = (1.0, 0.0)
            across = (0.0, 1.0)
        if draw_styled_sw_symbol(canvas, sw_style, dot, along, across, ink=ink):
            return

    if style != "default":
        along = None
        across = None
        if outlet_axes is not None:
            along, across = outlet_axes
        elif weld.insert_toward is not None:
            cand = _v2_norm(_v2_sub(proj.page(weld.insert_toward), dot))
            if cand != (0.0, 0.0):
                along = cand
                across = _iso_cross_dir(proj, along)
        if draw_styled_weld_symbol(canvas, style, proj, weld, dot, along, across, ink=ink):
            return

    if weld.joint != "SW" or (weld.insert_toward is None and outlet_axes is None):
        canvas.dot(dot, r=0.9)
        return

    if outlet_axes is not None:
        # Match the boss's plane, not the generic closest iso cross axis.
        along, across = outlet_axes
    else:
        # Project the insertion side so NTS warp and skew are already applied.
        along = _v2_norm(_v2_sub(proj.page(weld.insert_toward), dot))
        if along == (0.0, 0.0):
            canvas.dot(dot, r=0.9)
            return
        across = _iso_cross_dir(proj, along)
    half = _SW_SPINE_MM / 2
    spine_a = _v2_add(dot, _v2_scale(across, half))
    spine_b = _v2_add(dot, _v2_scale(across, -half))
    arm = _v2_scale(along, _SW_ARM_MM)
    canvas.polyline([_v2_add(spine_a, arm), spine_a, spine_b,
                     _v2_add(spine_b, arm)], width=0.5, record=False)


def _draw_dimension(canvas: _Canvas, proj: Projector, dim: Dimension,
                    units_coords: str, draw_centre: Vec2) -> bool:
    """Draw one dimension. False when it was inferred but could not be drawn.

    A dropped dimension used to be a bare `return`. It still went into
    `RenderResult.dimensions` and still got written to the sidecar with a
    real value, so the only evidence that a number was missing from the sheet
    was noticing the gap by eye. The caller now turns a False into a warning.
    """
    delta = tuple(t - f for f, t in zip(dim.p_from, dim.p_to))
    span_axes = _span_axes(proj, dim.p_from, delta,
                           coord_to_inch_factor(units_coords))
    if not span_axes:
        return False  # nothing measurable at this scale
    # Magnitude only: the side is chosen by collision scoring, and an
    # explicit sidecar offset_mm of 0 (flush on the run) is honoured.
    offset_mm = abs(dim.offset_mm)
    if len(span_axes) >= 2 and not dim.text:
        _draw_offset_box(canvas, proj, dim, delta, span_axes,
                         units_coords, draw_centre, offset_mm)
        return True
    # Axis-aligned (or overridden-text) segment: one dimension.
    geom, _ = _plan_best_dim(canvas, proj, dim.p_from, dim.p_to,
                             dim.computed_text(units_coords),
                             offset_mm, span_axes, draw_centre, auto=dim.kind == "auto")
    if geom is None:
        return False   # both ends project to the same page point
    _render_dim(canvas, geom)
    return True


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
    dimensioning each axis-aligned leg of the least-collision corner path.

    The box is the whole point of the callout -- it is what tells a fitter
    the run rolls -- so it is drawn before anything can fail, and every leg
    of the winning corner path is dimensioned even if one of them ends up
    crowded. ``axes`` has already been vetted for page-visible length, so
    no edge here is a hairline.
    """
    corners = _offset_box_corners(dim.p_from, delta, axes)
    for e3a, e3b in _offset_box_edges(corners):
        a, b = proj.page(e3a), proj.page(e3b)
        if _v2_len(_v2_sub(b, a)) > 0.4:
            canvas.dashed(a, b, width=0.22, dash=1.4, record=True)

    inch = coord_to_inch_factor(units_coords)

    def leg_text(ax: int) -> str:
        return format_feet_inches(abs(delta[ax]) * inch)

    best_order: tuple[int, ...] | None = None
    best_cost = 0.0
    for order in permutations(axes):
        cost, applied, prev = 0.0, frozenset(), dim.p_from
        for ax in order:
            nxt = corners[applied | {ax}]
            _, leg_score = _plan_best_dim(canvas, proj, prev, nxt, leg_text(ax),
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
        geom, _ = _plan_best_dim(canvas, proj, prev, nxt, leg_text(ax),
                                 offset_mm, [ax], draw_centre)
        if geom is not None:
            _render_dim(canvas, geom)
        applied, prev = applied | {ax}, nxt


def _draw_native_flow_arrows(
    canvas: _Canvas,
    proj: Projector,
    flow_arrows: list[FlowArrow],
    comps: list[tuple[Component, str]],
) -> None:
    """Render native PCF flow-direction arrows (FLOW-ARROW & component FLOW).

    Inline pipe flow arrows (``FLOW-ARROW`` information items or ``FLOW`` on a
    ``PIPE``) are drawn as crisp filled arrowheads centered on the projected
    pipe centerline (single arrowhead for FLOW 1/2, opposing double arrowheads
    for FLOW 3). Component-level ``FLOW`` attributes on valves, filters,
    safety discs, traps, and instruments are drawn as parallel offset arrows
    beside the component body so they stay clear of the symbol and any
    spindle/actuator.
    """
    pdf = canvas.pdf
    with pdf.local_context():
        for fa in flow_arrows:
            if fa.host_start is not None and fa.host_end is not None:
                p0 = proj.page(fa.host_start)
                p1 = proj.page(fa.host_end)
                axis3 = geometry.sub(fa.host_end, fa.host_start)
                span3 = geometry.length(axis3)
                if span3 > 1e-9:
                    u3 = geometry.scale(axis3, 1.0 / span3)
                    t = max(0.0, min(1.0, geometry.dot(geometry.sub(fa.point, fa.host_start), u3) / span3))
                else:
                    t = 0.5
                at = (p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t)
                seg2 = _v2_norm(_v2_sub(p1, p0))
                if seg2 == (0.0, 0.0):
                    continue
                d2 = seg2 if geometry.dot(fa.direction, geometry.normalize(axis3)) >= 0 else _v2_scale(seg2, -1.0)
            else:
                at = proj.page(fa.point)
                step = proj.page(geometry.add(fa.point, fa.direction))
                d2 = _v2_norm(_v2_sub(step, at))
                if d2 == (0.0, 0.0):
                    continue

            perp = _v2_perp(d2)

            if fa.inline:
                w_half = 1.1
                if fa.mode == 3:
                    # Bi-directional: opposing double arrowheads on the pipe centerline.
                    for sgn in (1.0, -1.0):
                        dx, dy = d2[0] * sgn, d2[1] * sgn
                        tip = (at[0] + dx * 2.5, at[1] + dy * 2.5)
                        base = (at[0] + dx * 0.4, at[1] + dy * 0.4)
                        tri = [
                            tip,
                            (base[0] + perp[0] * w_half, base[1] + perp[1] * w_half),
                            (base[0] - perp[0] * w_half, base[1] - perp[1] * w_half),
                        ]
                        pdf.set_line_width(0.2 * canvas.line_weight_scale)
                        pdf.polygon(tri, style="DF")
                    canvas.label_boxes.append((at[0] - 2.6, at[1] - 2.6, 5.2, 5.2))
                    canvas.record_distractor("flow_arrow", at, "native_inline_bidir")
                else:
                    tip = (at[0] + d2[0] * 1.9, at[1] + d2[1] * 1.9)
                    base = (at[0] - d2[0] * 1.7, at[1] - d2[1] * 1.7)
                    tri = [
                        tip,
                        (base[0] + perp[0] * w_half, base[1] + perp[1] * w_half),
                        (base[0] - perp[0] * w_half, base[1] - perp[1] * w_half),
                    ]
                    pdf.set_line_width(0.2 * canvas.line_weight_scale)
                    pdf.polygon(tri, style="DF")
                    canvas.label_boxes.append((at[0] - 2.2, at[1] - 2.2, 4.4, 4.4))
                    canvas.record_distractor("flow_arrow", at, "native_inline")
            else:
                # Component-level FLOW: parallel offset arrow clear of the body
                # and opposite any valve spindle/operator.
                side = perp if perp[1] <= 0 else _v2_scale(perp, -1.0)
                if fa.component_index is not None and 0 <= fa.component_index < len(comps):
                    comp = comps[fa.component_index][0]
                    spindle_vec = _FLAT_DIRECTIONS.get(
                        (comp.get("SPINDLE-DIRECTION") or "").strip().upper()
                    )
                    if spindle_vec is not None:
                        s_idx = next(i for i, n in enumerate(spindle_vec) if n)
                        spindle_2d = _v2_scale(_axis_screen_dirs(proj)[s_idx], spindle_vec[s_idx])
                        if side[0] * spindle_2d[0] + side[1] * spindle_2d[1] > 0:
                            side = _v2_scale(side, -1.0)
                    elif valve_operator(comp.description, comp.skey) or classify(comp.type) == "VALVE":
                        # Default valve decorations/stems sit on the upward side (y <= 0),
                        # so place component flow arrow on the opposite side (y > 0).
                        side = _v2_scale(side, -1.0)

                centre = _v2_add(at, _v2_scale(side, 3.8))
                half_len = 3.2 if fa.mode == 3 else 2.8
                p_back = _v2_sub(centre, _v2_scale(d2, half_len))
                p_head = _v2_add(centre, _v2_scale(d2, half_len))
                canvas.line(p_back, p_head, width=0.35, record=False)

                head_len = 2.0
                head_half = 0.85
                tips = [(p_head, d2), (p_back, _v2_scale(d2, -1.0))] if fa.mode == 3 else [(p_head, d2)]
                for tip, hdir in tips:
                    base = _v2_sub(tip, _v2_scale(hdir, head_len))
                    hperp = _v2_perp(hdir)
                    tri = [
                        tip,
                        (base[0] + hperp[0] * head_half, base[1] + hperp[1] * head_half),
                        (base[0] - hperp[0] * head_half, base[1] - hperp[1] * head_half),
                    ]
                    pdf.set_line_width(0.18 * canvas.line_weight_scale)
                    pdf.polygon(tri, style="DF")

                xs = [p_back[0], p_head[0]]
                ys = [p_back[1], p_head[1]]
                canvas.label_boxes.append((
                    min(xs) - 1.0, min(ys) - 1.0,
                    (max(xs) - min(xs)) + 2.0, (max(ys) - min(ys)) + 2.0,
                ))
                canvas.record_distractor("flow_arrow", centre, "native_offset")


def _draw_arrowhead(canvas: _Canvas, tip: Vec2, direction: Vec2) -> None:
    """An arrowhead at ``tip`` whose barbs run back along ``direction``."""
    perp = _v2_perp(direction)
    if canvas.heavy_dim_arrows:
        base = _v2_add(tip, _v2_scale(direction, _ARROW_MM * 1.25))
        half = _ARROW_HALF_MM * 1.35
        tri = [
            tip,
            _v2_add(base, _v2_scale(perp, half)),
            _v2_add(base, _v2_scale(perp, -half)),
        ]
        canvas.pdf.polygon(tri, style="F")
        return
    base = _v2_add(tip, _v2_scale(direction, _ARROW_MM))
    canvas.polyline([
        _v2_add(base, _v2_scale(perp, _ARROW_HALF_MM)), tip,
        _v2_add(base, _v2_scale(perp, -_ARROW_HALF_MM)),
    ], width=0.2, record=False)


# ---------------------------------------------------------------------------
# BOM / tables / furniture


def _bom_class(comp: Component) -> str:
    """Material class for accounting: the record type, except that a flange
    shipped as a COUPLING/OTHER record is counted as the flange it is, and a
    pulled bend (BEND with SKEY PB / PB+D) is counted as PIPE length."""
    if is_pulled_bend(comp.type, comp.skey):
        return "PIPE"
    if looks_like_flange(comp.type, comp.description, comp.skey):
        return "FLANGE"
    return classify(comp.type)


def _resolved_item_code(comp: Component, mat_item_codes: dict[str, str]) -> str | None:
    if comp.item_code:
        return comp.item_code
    mat_id = comp.get("MATERIAL-IDENTIFIER")
    if mat_id:
        return mat_item_codes.get(mat_id, mat_id)
    return None


def _is_excluded_from_bom(comp: Component) -> bool:
    mat_list = (comp.get("MATERIAL-LIST") or "").strip().upper()
    if mat_list == "EXCLUDE":
        return True
    if comp.has("NOT-ON-MATERIAL-LIST") or comp.has("BOLT-NOT-ON-MATERIAL-LIST"):
        return True
    return False


def _bom_key(comp: Component, mat_item_codes: dict[str, str] | None = None) -> tuple:
    item = _resolved_item_code(comp, mat_item_codes or {}) or "?"
    return (_bom_class(comp), item,
            (comp.description or "").strip().lower())


def _build_bom(doc: PcfDocument, comps: list[tuple[Component, str]]) -> dict:
    inch_factor = coord_to_inch_factor(doc.units_coords)
    materials = doc.materials_descriptions()
    mat_item_codes = doc.materials_item_codes()
    rows: dict[tuple, dict] = {}
    order = 0
    for idx, (comp, _ref) in enumerate(comps):
        cls = _bom_class(comp)
        if cls in ("CONNECTION", "MESSAGE", "GAP", "WELD", "FLOW_ARROW"):
            continue
        if _is_excluded_from_bom(comp):
            continue
        if (is_weld_coupling(comp.type, comp.description, comp.skey)
                and len(comp.end_points) >= 2
                and comp.end_points[0].distance_to(comp.end_points[-1]) * inch_factor
                <= GAP_COUPLING_MAX_INCHES):
            continue  # welds are counted in the weld table, not the BOM
        # Resolved the same way the row's own description is, below: plenty of
        # exports name the part only in the MATERIALS table.
        item_code = _resolved_item_code(comp, mat_item_codes)
        if not item_code:
            continue  # PCF V15 §9: components without ITEM-CODE / MATERIAL-IDENTIFIER are excluded from MTO
        mat_id = comp.get("MATERIAL-IDENTIFIER")
        desc = (
            comp.description
            or materials.get(item_code, "")
            or materials.get(mat_id or "", "")
        )
        if is_annotation_symbol(comp.type, desc, comp.skey):
            continue  # a slope arrow is a drawing mark, not material
        key = _bom_key(comp, mat_item_codes)
        row = rows.get(key)
        pulled = is_pulled_bend(comp.type, comp.skey)
        if row is None:
            bore = comp.bore
            nps = format_nps(bore_to_nps(bore, doc.units_bore)) if bore else ""
            description = desc or comp.type
            row = rows[key] = {
                "order": order, "item": item_code,
                "description": description, "nps": nps, "class": cls,
                "qty": 0, "length_in": 0.0, "weight": 0.0,
                "_callout_ids": set(), "_ucis": set(),
            }
            order += 1
        if not pulled or row["qty"] == 0:
            row["qty"] += 1
        if not pulled:
            row["_callout_ids"].add(idx)
        if comp.uci:
            row["_ucis"].add(comp.uci)
        if comp.weight:
            row["weight"] += comp.weight
        if pulled:
            row["length_in"] += pulled_bend_arc_length(
                comp, doc.units_coords, doc.units_bore
            ) * inch_factor
        elif cls == "PIPE":
            eps = comp.end_points
            if len(eps) >= 2:
                row["length_in"] += eps[0].distance_to(eps[1]) * inch_factor
    return rows


_CALLOUT_FONT = 6.0
_CALLOUT_CAP = _cap_height_mm(_CALLOUT_FONT)
_CALLOUT_PAD_MM = 0.6        # very tight padding around the number
_CALLOUT_LEADER_MM = 6.0     # shortest leader the placer will accept
_CALLOUT_CLEARANCE_MM = 1.0  # whitespace a box keeps from drawn geometry


# Whitespace a callout's *leader foot* keeps from a neighbouring fitting's
# anchor or a weld dot, in page mm. Inside this the leader reads as pointing
# at the neighbour rather than at the run.
_ANCHOR_CLEARANCE_MM = 3.0

# Where along a pipe its cut-piece callout may point, as fractions of the run.
# The midpoint is first so it still wins wherever it is clear, and today's
# sheets are unchanged; the quarter points are the escape route when a fitting
# is welded on at the middle.
_PIPE_ANCHOR_FRACTIONS = (0.5, 0.3, 0.7)


def _pipe_anchor_options(comp: Component, proj: Projector) -> list[Vec2]:
    """Points along a pipe its callout leader may land on, best first.

    A pipe's anchor was hard-wired to the midpoint of its projected body, and
    a midpoint is exactly where a branch tends to be: an olet welded into the
    middle of a run put the cut-piece leader on the olet symbol and its weld
    dot every time, with the balloon then squeezed between the olet's own
    number and the spool label. The box could move; the foot could not.
    """
    eps = comp.end_points
    if len(eps) < 2:
        return []
    a, b = proj.page(eps[0].xyz), proj.page(eps[-1].xyz)
    span = _v2_sub(b, a)
    return [_v2_add(a, _v2_scale(span, t)) for t in _PIPE_ANCHOR_FRACTIONS]


def _crowding_cost(point: Vec2, occupied: list[Vec2]) -> float:
    """What it costs to land a leader foot at ``point``.

    Priced per neighbour rather than as a yes/no, so a foot with one fitting
    nearby beats one with three, and a foot that merely comes close beats one
    that lands on top.
    """
    cost = 0.0
    for other in occupied:
        gap = _v2_len(_v2_sub(point, other))
        if gap < _ANCHOR_CLEARANCE_MM:
            cost += 4.0 * (1.0 - gap / _ANCHOR_CLEARANCE_MM)
    return cost


def _draw_callout_box(canvas: _Canvas, anchor: Vec2, label: str,
                      draw_centre: Vec2,
                      options: list[Vec2] | None = None,
                      occupied: list[Vec2] | None = None) -> tuple[Vec2, Vec2]:
    """One square callout box, standing off the run with a leader to it.

    The single style used for **everything the shop has to identify** -- a
    fitting's item number and a cut piece's label alike. They are the same
    kind of mark (this is the part in front of you, here is its number in the
    table), so drawing them differently only asks the reader to learn two
    conventions for one idea.

    Cut labels used to be written bare against the centreline with no leader.
    That saved a line and cost clarity: with no leader, which run a label
    belongs to is inferred from proximity alone, and on a busy sheet -- or
    wherever the not-to-scale warp brings two runs close -- proximity is not
    an answer. Every callout now stands clear of the centreline and points.
    """
    canvas.pdf.set_font("Helvetica", size=_CALLOUT_FONT)
    tw = canvas.pdf.get_string_width(label)
    side = max(tw, _CALLOUT_CAP) + 2 * _CALLOUT_PAD_MM
    if options:
        anchor, pos = canvas.place_label_multi(
            options, side, side, draw_centre,
            min_leader=_CALLOUT_LEADER_MM, avoid_geometry=True,
            clearance=_CALLOUT_CLEARANCE_MM,
            anchor_cost=lambda p: _crowding_cost(p, occupied or []))
    else:
        pos = canvas.place_label(anchor, side, side, draw_centre,
                                 min_leader=_CALLOUT_LEADER_MM,
                                 avoid_geometry=True,
                                 clearance=_CALLOUT_CLEARANCE_MM)
    # Keep the ordinary search unchanged unless its final white knockout
    # would cover an existing annotation/weld mark. In that case try a
    # bounded finer search for a non-overlapping box before drawing any ink.
    chosen_box = canvas.label_boxes.pop()
    if any(_boxes_overlap(chosen_box, other, 0.45)
           for other in canvas.label_boxes + canvas.weld_boxes):
        candidates = []
        for foot in options or [anchor]:
            alt, alt_box, score = canvas._best_placement(
                foot, side, side, draw_centre, _CALLOUT_LEADER_MM, True,
                _CALLOUT_CLEARANCE_MM, expanded=True,
            )
            if math.isfinite(score):
                candidates.append((score + _crowding_cost(foot, occupied or []),
                                   foot, alt, alt_box))
        if candidates:
            _, anchor, pos, chosen_box = min(candidates, key=lambda item: item[0])
        else:
            canvas.crowded_callouts.append(label)
    canvas.label_boxes.append(chosen_box)

    # Leader to the box *edge*, so the run of it is visible rather than
    # buried under the knockout, then the box over the top of it.
    edge = _box_edge_toward(pos, anchor, side, side)
    canvas.line(anchor, edge, width=0.15)
    with canvas.pdf.local_context():
        canvas.pdf.set_fill_color(255, 255, 255)
        canvas.pdf.set_line_width(0.3)
        canvas.pdf.rect(pos[0] - side / 2, pos[1] - side / 2, side, side,
                        style="DF")
    canvas.text((pos[0], pos[1] + _CALLOUT_CAP / 2), label, size=_CALLOUT_FONT)
    return anchor, pos


def _draw_callouts(canvas: _Canvas, proj: Projector, comps, anchors, bom_rows,
                   pipe_labels: dict[int, str], draw_centre,
                   every_instance: bool = True,
                   weld_dots: list[Vec2] | None = None,
                   mat_item_codes: dict[str, str] | None = None) -> list[Callout]:
    """Draw component callouts -- one style for materials and cut pieces.

    Pipe pieces carry their cut-list name (e.g. "2A") and everything else its
    BOM item number, but both are drawn as the same square box offset from
    the centreline with a leader to the component. Pipe labels are placed
    first, so where the sheet is tight they get the shorter leaders: a cut
    piece is bound to one specific run, while an item number identifies a
    fitting that the box itself sits beside.

    With ``every_instance`` (the default) each component on the sheet gets its
    own box, so a BOM row of qty 6 balloons six times -- a fitter has to be
    able to identify the fitting in front of them, and a single balloon on one
    of six identical elbows does not do that. With it False only the first
    instance of each BOM row is ballooned.

    A **pipe** callout gets three places along its run to point at rather than
    one; a **fitting**'s stays on the fitting, because a balloon that does not
    point at the part it numbers is worse than a crowded one.
    """
    callouts: list[Callout] = []
    dots = list(weld_dots or [])

    # -- pass 1: pipe cut-piece labels --------------------------------------
    for idx, (comp, _ref) in enumerate(comps):
        if idx not in anchors or classify(comp.type) != "PIPE":
            continue
        label = pipe_labels.get(idx)
        if not label:
            continue
        anchor = anchors[idx]
        # What the foot must keep clear of: every *other* component's anchor
        # and every weld dot. The pipe's own anchor is excluded -- it is one
        # of the candidates, and a run must not be crowded out by itself.
        occupied = [p for i, p in anchors.items() if i != idx] + dots
        anchor, pos = _draw_callout_box(
            canvas, anchor, label, draw_centre,
            options=_pipe_anchor_options(comp, proj) or [anchor],
            occupied=occupied)
        callouts.append(Callout(
            item=label, kind="pipe", x_mm=round(pos[0], 2), y_mm=round(pos[1], 2),
            anchor_x_mm=round(anchor[0], 2), anchor_y_mm=round(anchor[1], 2),
            leadered=True))

    # -- pass 2: material item-number callouts ------------------------------
    done: set[tuple] = set()
    for idx, (comp, _ref) in enumerate(comps):
        if idx not in anchors or classify(comp.type) == "PIPE" or is_pulled_bend(comp.type, comp.skey):
            continue
        key = _bom_key(comp, mat_item_codes)
        row = bom_rows.get(key)
        if row is None:
            continue
        if not every_instance:
            if key in done:
                continue
            done.add(key)
        anchor = anchors[idx]
        _anchor, pos = _draw_callout_box(canvas, anchor, str(row["item"]),
                                         draw_centre)
        callouts.append(Callout(
            item=str(row["item"]), kind="material",
            x_mm=round(pos[0], 2), y_mm=round(pos[1], 2),
            anchor_x_mm=round(anchor[0], 2), anchor_y_mm=round(anchor[1], 2),
            leadered=True))

    return callouts


def _wrap_notes(pdf, notes: list[str], width: float) -> list[str]:
    """Preserve note text; wrap at words or split an overlong identifier."""
    lines = []
    for n, note in enumerate(notes, start=1):
        line = f"{n}."
        for word in note.split():
            candidate = f"{line} {word}" if line else word
            if pdf.get_string_width(candidate) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            while pdf.get_string_width(word) > width:
                end = 1
                while end < len(word) and pdf.get_string_width(word[:end + 1]) <= width:
                    end += 1
                lines.append(word[:end])
                word = word[end:]
            line = word
        lines.append(line)
    return lines


def _draw_notes(canvas: _Canvas, notes: list[str], region: tuple,
                anchors: list[Vec2]) -> bool:
    """Wrap and reserve only a clear upper sheet corner, else defer to appendix."""
    rx, ry, rw, rh = region
    y = ry + 22.0
    pdf = canvas.pdf
    pdf.set_font("Helvetica", style="B", size=6.5)
    heading_width = pdf.get_string_width("NOTES:")
    pdf.set_font("Helvetica", size=6.0)
    lines = _wrap_notes(pdf, notes, min(85.0, rw * 0.33))
    line_h = 3.0
    width = max(heading_width, *(pdf.get_string_width(line) for line in lines))
    height = line_h * len(lines) + 3.6
    if y - 2.6 + height > ry + rh * 0.52:
        return False
    for x in (rx + 2.0, rx + rw - width - 2.0):
        box = (x - 1.0, y - 2.6, width + 2.0, height)
        if any(_boxes_overlap(box, other, 0.5)
               for other in canvas.label_boxes + canvas.weld_boxes):
            continue
        if any(_seg_hits_box(p, q, box) for p, q in canvas.segments):
            continue
        if any(_boxes_overlap(box, (ax - 3, ay - 3, 6, 6), 0.5)
               for ax, ay in anchors):
            continue
        pdf.set_font("Helvetica", style="B", size=6.5)
        pdf.text(x, y, "NOTES:")
        pdf.set_font("Helvetica", size=6.0)
        for n, line in enumerate(lines, start=1):
            pdf.text(x, y + n * line_h, line)
        canvas.label_boxes.append(box)
        return True
    return False


def _draw_nts_stamp(canvas: _Canvas, region: tuple, *, review: bool = False) -> None:
    """Bold NOT TO SCALE stamp, bottom-left of the drawing area. Its box is
    registered so callouts and dimensions route around it."""
    rx, ry, _rw, rh = region
    pdf = canvas.pdf
    text = "NOT TO SCALE"
    if review:
        text += "  /  SMALL VALVES: REVIEW VIEW OR SPLIT SHEET"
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


def _group_cut_rows(pieces: list[CutPiece], comps, units: str
                    ) -> tuple[list[tuple[CutPiece, int]], dict[int, str]]:
    """Conservatively group interchangeable unbranched stock cuts.

    Scope an item code to its PCF pipeline and preserve explicit material/spec
    and end prep distinctions. Only numeric noise is tolerated: the reference
    length of the first group member never moves, so errors cannot chain.
    """
    factor = coord_to_inch_factor(units)
    tolerance = 1e-6 / factor  # one millionth of an inch, in native units
    groups: list[tuple[CutPiece, int]] = []
    candidates: dict[tuple, int] = {}
    labels: dict[int, str] = {}
    stock_fields = ("MATERIAL-IDENTIFIER", "MATERIAL", "MATERIAL-GRADE",
                    "PIPING-SPEC", "SPEC", "SCHEDULE", "PIPE-SCHEDULE",
                    "WALL-THICKNESS", "END1-PREP", "END2-PREP")

    def prep(info):
        if info is None or not info.connection:
            return None
        return (info.connection.strip().upper(), info.weld_gap is None,
                round(info.weld_gap or 0.0, 8))

    for piece in sorted(pieces, key=lambda p: -p.cut_length):
        index = piece.comp_index
        key = None
        if (piece.item_code and piece.nps != "?" and not piece.branches
                and index is not None and 0 <= index < len(comps)):
            a, b = prep(piece.end1_info), prep(piece.end2_info)
            if a and b:
                comp = comps[index][0]
                key = (piece.pipeline, piece.item_code, piece.description, piece.nps,
                       tuple(comp.get(field) for field in stock_fields),
                       tuple(sorted((a, b))), piece.cut_length_text(units))
        candidate = candidates.get(key) if key is not None else None
        if candidate is not None and abs(groups[candidate][0].cut_length - piece.cut_length) <= tolerance:
            representative, qty = groups[candidate]
            groups[candidate] = (representative, qty + 1)
        else:
            representative = piece
            if key is not None:
                candidates[key] = len(groups)
            groups.append((piece, 1))
        if index is not None:
            labels[index] = representative.label
    return groups, labels


def _wrap_cell_text(pdf, text: str, max_w_mm: float,
                    max_lines: int = 3) -> list[str]:
    """Wrap table-cell text cleanly within ``max_w_mm`` at the active font.

    Breaks on spaces first and splits long unbroken tokens if needed so text
    never bleeds into the adjacent column.
    """
    raw = str(text or "").strip()
    if not raw:
        return [""]
    limit = max(4.0, float(max_w_mm))
    if pdf.get_string_width(raw) <= limit:
        return [raw]

    lines: list[str] = []
    cur = ""
    for word in raw.split():
        candidate = f"{cur} {word}".strip() if cur else word
        if pdf.get_string_width(candidate) <= limit:
            cur = candidate
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if pdf.get_string_width(word) <= limit:
            cur = word
        else:
            # Split an overly long unbroken token across lines.
            chunk = ""
            for ch in word:
                if chunk and pdf.get_string_width(chunk + ch) > limit:
                    lines.append(chunk)
                    chunk = ch
                else:
                    chunk += ch
            cur = chunk
    if cur:
        lines.append(cur)

    if len(lines) > max_lines:
        tail = " ".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [_fit_text(pdf, tail, limit)]
    return lines or [""]


def _draw_bom_panel(canvas: _Canvas, bom_rows: dict, cut_rows: list[tuple[CutPiece, int]],
                    welds: list[Weld], doc: PcfDocument,
                    x: float, y: float, w: float, h: float,
                    show_cut_table: bool, show_weld_summary: bool,
                    grouped_cuts: bool = False) -> tuple[bool, list[tuple[CutPiece, int]]]:
    """Return the BOM overflow status and any cut rows to continue."""
    bom_truncated = False
    remaining_cuts: list[tuple[CutPiece, int]] = []
    pdf = canvas.pdf
    pdf.set_line_width(0.3)
    pdf.line(x, y, x, y + h)

    cursor = y + 4
    canvas.text((x + w / 2, cursor), "BILL OF MATERIALS", size=7.5)
    cursor += 2.0

    rows = sorted(bom_rows.values(), key=lambda r: (1 if r.get("role") == "jacket" else 0,
                                                    _item_sort_key(r["item"])))

    col_item = x + 1.5
    col_nps = x + w - 22.0
    col_qty = x + w - 9.5

    pdf.set_font("Helvetica", size=5.5)
    max_pc_w = max(
        [pdf.get_string_width("PC")]
        + [pdf.get_string_width(str(r["item"])) for r in rows]
    )
    # Keep classic 7.5 mm first column for short item codes, expand for long codes
    # while preserving at least 24 mm for DESCRIPTION (which wraps if squeezed).
    bom_max_first_w = max(7.5, (col_nps - col_item) - 24.0 - 1.5)
    bom_first_w = min(max(7.5, max_pc_w + 2.0), bom_max_first_w)
    col_desc = col_item + bom_first_w
    desc_col_w = max(12.0, col_nps - col_desc - 1.5)
    pc_col_w = max(6.0, bom_first_w - 1.5)

    pdf.text(col_item, cursor + 2.4, "PC")
    pdf.text(col_desc, cursor + 2.4, "DESCRIPTION")
    pdf.text(col_nps, cursor + 2.4, "NPS")
    pdf.text(col_qty, cursor + 2.4, "QTY")
    cursor += 3.4
    pdf.line(x, cursor, x + w, cursor)

    line_step = 2.6
    row_pad = 0.4
    for row in rows:
        pdf.set_font("Helvetica", size=5.5)
        pc_lines = _wrap_cell_text(pdf, str(row["item"]), pc_col_w, max_lines=2)
        desc_lines = _wrap_cell_text(pdf, row["description"], desc_col_w, max_lines=3)
        n_lines = max(len(pc_lines), len(desc_lines))
        row_h = n_lines * line_step + row_pad
        if cursor + row_h > y + h - (30 if show_cut_table else 8):
            pdf.text(col_item, cursor + 2.6, "...")
            cursor += 3.0
            bom_truncated = True
            break
        qty = (format_feet_inches(row["length_in"]) if row["class"] == "PIPE"
               else str(row["qty"]))
        for li, txt in enumerate(pc_lines):
            pdf.text(col_item, cursor + 2.6 + li * line_step, txt)
        for li, txt in enumerate(desc_lines):
            pdf.text(col_desc, cursor + 2.6 + li * line_step, txt)
        pdf.text(col_nps, cursor + 2.6, row["nps"])
        pdf.text(col_qty, cursor + 2.6, qty)
        cursor += row_h

    if show_cut_table and cut_rows:
        cursor += 3.0
        canvas.text((x + w / 2, cursor + 2), "CUT LIST", size=7.0)
        cursor += 4.0
        pdf.set_font("Helvetica", size=5.5)
        has_end_tags = any(
            (p.end1_info and p.end1_info.end_tag) or (p.end2_info and p.end2_info.end_tag)
            for p, _ in cut_rows
        )
        max_cut_w = max(
            [pdf.get_string_width("CUT")]
            + [pdf.get_string_width(str(p.label)) for p, _ in cut_rows]
        )
        if grouped_cuts:
            col_c4 = x + w - 9.5
            col_c3 = col_c4 - 18.0
            headings = ("CUT", "NPS", "LENGTH", "QTY")
            tail_cols = (col_c3, col_c4)
        elif has_end_tags:
            col_c4 = x + w - 16.5
            col_c3 = col_c4 - 18.5
            headings = ("CUT", "NPS", "LENGTH", "ENDS")
            tail_cols = (col_c3, col_c4)
        else:
            col_c3 = col_nps
            headings = ("CUT", "NPS", "LENGTH")
            tail_cols = (col_c3,)

        # Adjustable CUT first column; preserve room for NPS (which wraps if squeezed).
        cut_min_col2_w = 10.5
        cut_max_first_w = max(7.5, (col_c3 - col_item) - cut_min_col2_w - 1.5)
        cut_first_w = min(max(7.5, max_cut_w + 2.0), cut_max_first_w)
        col_cut_nps = col_item + cut_first_w
        cut_col1_w = max(6.0, cut_first_w - 1.5)
        cut_col2_w = max(8.0, col_c3 - col_cut_nps - 1.5)
        cut_cols = (col_item, col_cut_nps, *tail_cols)

        for cx, heading in zip(cut_cols, headings):
            pdf.text(cx, cursor + 2.4, heading)
        cursor += 3.2
        pdf.line(x, cursor, x + w, cursor)
        for i, (piece, qty) in enumerate(cut_rows):
            pdf.set_font("Helvetica", size=5.5)
            cut_lines = _wrap_cell_text(pdf, str(piece.label), cut_col1_w, max_lines=2)
            nps_lines = _wrap_cell_text(pdf, str(piece.nps), cut_col2_w, max_lines=2)
            n_lines = max(len(cut_lines), len(nps_lines))
            row_h = n_lines * line_step + row_pad
            if cursor + row_h > y + h - 12:
                canvas.text((x + w / 2, y + h - 6.5),
                            "CUT LIST CONTINUED ON PAGE 2", size=6.0)
                remaining_cuts = cut_rows[i:]
                break
            if grouped_cuts:
                tail_vals = (piece.cut_length_text(doc.units_coords), str(qty))
            elif has_end_tags:
                t1 = piece.end1_info.end_tag if piece.end1_info else ""
                t2 = piece.end2_info.end_tag if piece.end2_info else ""
                end_txt = f"{t1 or '-'}/{t2 or '-'}" if (t1 or t2) else ""
                tail_vals = (piece.cut_length_text(doc.units_coords), end_txt)
            else:
                tail_vals = (piece.cut_length_text(doc.units_coords),)
            for li, txt in enumerate(cut_lines):
                pdf.text(col_item, cursor + 2.6 + li * line_step, txt)
            for li, txt in enumerate(nps_lines):
                pdf.text(col_cut_nps, cursor + 2.6 + li * line_step, txt)
            for cx, value in zip(tail_cols, tail_vals):
                pdf.text(cx, cursor + 2.6, value)
            cursor += row_h

    # Weld summary at panel bottom.
    counts: dict[str, int] = {}
    if show_weld_summary:
        for weld in welds:
            counts[weld.label] = counts.get(weld.label, 0) + 1
    if counts:
        summary = "  ".join(f"{label}: {n}" for label, n in sorted(counts.items()))
        canvas.text((x + w / 2, y + h - 2.0), f"WELDS - {summary}", size=6.0)

    return bom_truncated, remaining_cuts


def _appendix_header(canvas: _Canvas, title: str, doc: PcfDocument,
                     options: RenderOptions, page_w: float, page_h: float,
                     border: float) -> None:
    pdf = canvas.pdf
    pdf.add_page()
    _draw_border(canvas, page_w, page_h, border)
    drawing = options.drawing_no or (Path(doc.source_path).stem if doc.source_path else "")
    canvas.text((page_w / 2, border + 7), title, size=11.0)
    canvas.text((page_w / 2, border + 12),
                f"{drawing}  |  REV {options.revision}  |  DRAWING ON PAGE 1  |  PAGE {pdf.page_no()}",
                size=8.0)


def _cut_appendix_capacity(page_h: float, border: float) -> int:
    return max(1, int((page_h - 2 * border - 31.0) // 4.0))


def _cut_appendix_page_count(n: int, page_h: float, border: float) -> int:
    capacity = _cut_appendix_capacity(page_h, border)
    return (n + capacity - 1) // capacity


def _draw_cut_appendix(canvas: _Canvas, cuts: list[tuple[CutPiece, int]], doc: PcfDocument,
                       options: RenderOptions, page_w: float, page_h: float,
                       border: float, *, grouped_cuts: bool = False) -> None:
    """Continue exactly the unprinted rows on the same paper size."""
    pdf = canvas.pdf
    top, row_h = border + 23.0, 4.0
    capacity = _cut_appendix_capacity(page_h, border)
    x = border + 6.0
    has_end_tags = any(
        (p.end1_info and p.end1_info.end_tag) or (p.end2_info and p.end2_info.end_tag)
        for p, _ in cuts
    )
    pdf.set_font("Helvetica", size=7)
    max_cut_w = max(
        [pdf.get_string_width("CUT")]
        + [pdf.get_string_width(str(p.label)) for p, _ in cuts]
    )
    col1_w = max(40.0, min(95.0, max_cut_w + 6.0))
    col2_w = 25.0
    col3_w = 50.0
    for i in range(0, len(cuts), capacity):
        _appendix_header(canvas, "CUT LIST CONTINUATION", doc, options, page_w, page_h, border)
        pdf.set_font("Helvetica", style="B", size=7)
        if grouped_cuts:
            columns = (0.0, col1_w, col1_w + col2_w, col1_w + col2_w + col3_w)
            headings = ("CUT", "NPS", "LENGTH", "QTY")
        elif has_end_tags:
            columns = (0.0, col1_w, col1_w + col2_w, col1_w + col2_w + col3_w)
            headings = ("CUT", "NPS", "LENGTH", "ENDS")
        else:
            columns = (0.0, col1_w, col1_w + col2_w)
            headings = ("CUT", "NPS", "LENGTH")
        for dx, label in zip(columns, headings):
            pdf.text(x + dx, top - 2.0, label)
        pdf.set_line_width(0.25)
        pdf.line(x, top, page_w - x, top)
        pdf.set_font("Helvetica", size=7)
        for n, (piece, qty) in enumerate(cuts[i:i + capacity], start=1):
            y = top + n * row_h
            if grouped_cuts:
                vals = (str(piece.label), piece.nps, piece.cut_length_text(doc.units_coords), str(qty))
            elif has_end_tags:
                t1 = piece.end1_info.end_tag if piece.end1_info else ""
                t2 = piece.end2_info.end_tag if piece.end2_info else ""
                end_txt = f"{t1 or '-'}/{t2 or '-'}" if (t1 or t2) else ""
                vals = (str(piece.label), piece.nps, piece.cut_length_text(doc.units_coords), end_txt)
            else:
                vals = (str(piece.label), piece.nps, piece.cut_length_text(doc.units_coords))
            for dx, text in zip(columns, vals):
                pdf.text(x + dx, y, text)



def _draw_notes_appendix(canvas: _Canvas, notes: list[str], doc: PcfDocument,
                         options: RenderOptions, page_w: float, page_h: float,
                         border: float) -> None:
    pdf = canvas.pdf
    x, top, row_h = border + 6.0, border + 22.0, 4.0
    pdf.set_font("Helvetica", size=8)
    lines = _wrap_notes(pdf, notes, page_w - 2 * x)
    capacity = max(1, int((page_h - border - 8.0 - top) // row_h))
    for i in range(0, len(lines), capacity):
        _appendix_header(canvas, "DRAWING NOTES", doc, options, page_w, page_h, border)
        pdf.set_font("Helvetica", size=8)
        for n, line in enumerate(lines[i:i + capacity]):
            pdf.text(x, top + n * row_h, line)


def _item_sort_key(item: str):
    try:
        return (0, int(item), item)
    except (TypeError, ValueError):
        return (1, 0, str(item))


# Field *labels* in the title block stay a step below their values, which is
# the hierarchy the block already read with. Only the values are held to
# _SHEET_FONT -- they are the part anyone actually reads off the sheet.
_TITLE_LABEL_FONT = 6.5


def _fit_text(pdf, text: str, width_mm: float) -> str:
    """``text`` trimmed to fit ``width_mm`` at the current font, with an ellipsis.

    A fixed character count cannot do this job: it was 52 characters, chosen
    against a 6.5 pt font, and it cut every real drawing number mid-word
    ("...COOLING TOWER-01 02-16-2") while leaving most of the column empty.
    The column is wide; measure it.
    """
    if pdf.get_string_width(text) <= width_mm:
        return text
    ellipsis = "..."
    room = max(0.0, width_mm - pdf.get_string_width(ellipsis))
    cut = text
    while cut and pdf.get_string_width(cut) > room:
        cut = cut[:-1]
    return cut + ellipsis if cut else ""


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

    printed_date = (_format_us_date(options.date) if options.date
                    else _date.today().isoformat())
    rev_value = (f"{options.revision} - {options.rev_desc}"
                 if options.rev_desc else str(options.revision))
    fields = [
        ("PROJECT", options.project), ("JOB", options.job),
        ("LINE", pipeline_refs),
        ("DRAWING NO.", options.drawing_no or (Path(doc.source_path).stem
                                               if doc.source_path else "")),
        ("DATE", printed_date), ("REV", rev_value),
    ]
    # Split the width right of the logo between the two field columns and the
    # optional DRAWING PROPERTIES / REQUIREMENTS / REVISIONS list columns.
    rev_lines = _format_rev_rows(options.rev_rows)
    avail_w = w - logo_w - 4
    n_lists = ((1 if options.properties else 0)
               + (1 if options.requirements else 0)
               + (1 if rev_lines else 0))
    fields_frac = {0: 1.0, 1: 0.64, 2: 0.50, 3: 0.42}[n_lists]
    col_w = avail_w * fields_frac / 2
    list_w = (avail_w * (1 - fields_frac) / n_lists) if n_lists else 0.0
    for n, (label, value) in enumerate(fields):
        col = n % 2
        row = n // 2
        fx = fields_x + col * col_w
        fy = y + 4 + row * (h - 6) / 3
        pdf.set_font("Helvetica", size=_TITLE_LABEL_FONT)
        pdf.text(fx, fy, label)
        pdf.set_font("Helvetica", size=_SHEET_FONT)
        pdf.text(fx, fy + 3.4, _fit_text(pdf, str(value), col_w - 4))

    # Drawing properties, requirements, and optional revision rows on the right end.
    list_x = fields_x + 2 * col_w + 4
    if options.properties:
        _draw_title_list(pdf, list_x, y, h, "DRAWING PROPERTIES",
                         [f"{k}: {v}" for k, v in options.properties.items()])
        list_x += list_w
    if options.requirements:
        _draw_title_list(pdf, list_x, y, h, "REQUIREMENTS", options.requirements)
        list_x += list_w
    if rev_lines:
        _draw_title_list(pdf, list_x, y, h, "REVISIONS", rev_lines)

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


def _format_us_date(raw: str) -> str:
    """Format an ISO YYYY-MM-DD date string as MM/DD/YY; pass other strings through."""
    text = str(raw).strip()
    try:
        dt = _date.fromisoformat(text)
        return dt.strftime("%m/%d/%y")
    except ValueError:
        return text


def _format_rev_rows(rev_rows: list[str]) -> list[str]:
    """Format repeatable 'NO|DESC|BY|DATE' revision strings into compact lines."""
    out: list[str] = []
    for raw in rev_rows:
        parts = [p.strip() for p in str(raw).split("|")]
        if len(parts) >= 4:
            out.append(f"R{parts[0]} {parts[1]} ({parts[2]}, {parts[3]})")
        elif len(parts) >= 2:
            out.append(" - ".join(p for p in parts if p))
        elif parts and parts[0]:
            out.append(parts[0])
    return out


def _append_jacket_bom(bom_rows: dict, jdoc: PcfDocument,
                       jcomps: list[tuple[Component, str]]) -> None:
    """Append jacket BOM rows after core rows with sequential item numbers."""
    j_rows = _build_bom(jdoc, jcomps)
    if not j_rows:
        return
    max_num = 0
    for r in bom_rows.values():
        try:
            max_num = max(max_num, int(r["item"]))
        except (TypeError, ValueError):
            pass
    next_num = max(max_num, len(bom_rows)) + 1
    base_order = len(bom_rows)
    for idx, row in enumerate(sorted(j_rows.values(), key=lambda r: _item_sort_key(r["item"]))):
        row["role"] = "jacket"
        row["order"] = base_order + idx
        row["item"] = str(next_num)
        next_num += 1
        desc = row["description"]
        if not desc.startswith("[JACKET]"):
            row["description"] = f"[JACKET] {desc}"
        bom_rows[("jacket", row["class"], row["item"], desc.lower())] = row


def _clip_line_to_rect(
    x0: float, y0: float, x1: float, y1: float,
    rx0: float, ry0: float, rx1: float, ry1: float,
) -> tuple[float, float, float, float] | None:
    """Liang-Barsky clip of segment (x0, y0)-(x1, y1) to [rx0, rx1] x [ry0, ry1]."""
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x0 - rx0),
        (dx, rx1 - x0),
        (-dy, y0 - ry0),
        (dy, ry1 - y0),
    ):
        if abs(p) < 1e-12:
            if q < 0:
                return None
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    return (x0 + t0 * dx, y0 + t0 * dy, x0 + t1 * dx, y0 + t1 * dy)


def _draw_iso_grid(canvas: _Canvas, region: tuple[float, float, float, float],
                   spacing_mm: float = 8.5) -> None:
    """Draw faint isometric (vertical + +/-30 deg) grid paper inside ``region``.

    Strictly lighter than dimension markups (0.08 mm pale blue-gray vs solid
    black 0.20+ mm dimensions). Benchmark/training simulation only.
    """
    rx, ry, rw, rh = region
    rx1, ry1 = rx + rw, ry + rh
    pdf = canvas.pdf
    tan30 = math.tan(math.radians(30.0))
    step_x = spacing_mm * math.cos(math.radians(30.0))

    with pdf.local_context():
        pdf.set_draw_color(216, 226, 238)
        pdf.set_line_width(0.08)

        # Vertical grid lines
        x = rx + step_x
        while x < rx1:
            pdf.line(x, ry, x, ry1)
            x += step_x

        # +30 deg and -30 deg diagonal lines (y = c +/- tan30 * (x - rx))
        y_span = rw * tan30
        c = ry - y_span
        while c <= ry1 + y_span:
            seg1 = _clip_line_to_rect(rx, c, rx1, c + y_span, rx, ry, rx1, ry1)
            if seg1 is not None:
                pdf.line(*seg1)
            seg2 = _clip_line_to_rect(rx, c, rx1, c - y_span, rx, ry, rx1, ry1)
            if seg2 is not None:
                pdf.line(*seg2)
            c += spacing_mm
