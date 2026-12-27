"""Deterministic pipe cut-length calculation.

Cut lengths come straight from END-POINT distance arithmetic -- no
inference. The rules, in order:

1. ``CUT-PIECE-LENGTH`` on the component wins outright (explicit override).
2. Otherwise length = |EP1 - EP2| in native units.
3. ``CUT-PIECE-ALLOWANCE EP1|EP2 <v>`` records are added per end.
4. An optional uniform ``extra_gap`` per welded end can be subtracted for
   dialects that model welds as zero-length records (classic Isogen); in the
   dominant Revit dialect the root gap is already modelled as a short "gap
   coupling" between the pipe ends, so the geometric length is already the
   cut length. Adjacent weld gaps found at each end are reported either way
   so nothing is silent.

Each cut piece also reports what sits at each end (description + connection)
and any set-on branches landing along the pipe (position from end 1,
bore, direction) so a fitter can lay out the piece without the drawing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import geometry
from .model import Component, PcfDocument, Point
from .skeys import classify, is_pulled_bend, joint_from_skey
from .units import bore_to_nps, coord_to_inch_factor, format_feet_inches, format_nps
from .welds import _is_gap_coupling, _weld_category


def pulled_bend_arc_length(
    comp: Component,
    units_coords: str,
    units_bore: str,
) -> float:
    """Arc length of a pulled BEND in native coordinate units (PCF V15 §20).

    Precedence:
    1. Explicit ``CUT-PIECE-LENGTH`` override on the bend.
    2. ``BEND-RADIUS`` (either ``<N>D`` bore multiplier or native length) * angle.
    3. Tangent-intersection geometry ``(L / tan(theta / 2)) * theta`` from
       ``END-POINT``s and ``CENTRE-POINT``.
    4. Chord fallback ``|EP1 - EP2|``.
    """
    override = comp.get("CUT-PIECE-LENGTH")
    if override is not None:
        try:
            return float(override.split()[0])
        except (ValueError, IndexError):
            pass

    eps = comp.end_points
    cps = comp.centre_points

    theta: float | None = None
    if comp.angle_degrees is not None and 0.0 < comp.angle_degrees <= 360.0:
        theta = math.radians(comp.angle_degrees)
    elif len(eps) >= 2 and cps:
        v1 = geometry.normalize(geometry.sub(cps[0].xyz, eps[0].xyz))
        v2 = geometry.normalize(geometry.sub(eps[1].xyz, cps[0].xyz))
        if geometry.length(v1) > 1e-6 and geometry.length(v2) > 1e-6:
            cos_a = max(-1.0, min(1.0, geometry.dot(v1, v2)))
            ang = math.acos(cos_a)
            if ang > 1e-4:
                theta = ang
    if theta is None:
        theta = math.pi / 2.0

    radius: float | None = None
    raw_rad = (comp.get("BEND-RADIUS") or "").strip().upper()
    if raw_rad:
        tok = raw_rad.split()[0]
        if tok.endswith("D"):
            try:
                mult = float(tok[:-1])
                bore = comp.bore
                if bore is not None and mult > 0:
                    nps_in = bore_to_nps(bore, units_bore)
                    radius = mult * (nps_in / coord_to_inch_factor(units_coords))
            except ValueError:
                pass
        else:
            try:
                val = float(tok)
                if val > 0:
                    radius = val
            except ValueError:
                pass

    if radius is None and len(eps) >= 2 and cps:
        leg = 0.5 * (eps[0].distance_to(cps[0]) + eps[1].distance_to(cps[0]))
        half_tan = math.tan(theta / 2.0)
        if leg > 1e-6 and half_tan > 1e-6:
            radius = leg / half_tan

    if radius is not None and radius > 0:
        return radius * theta
    if len(eps) >= 2:
        return eps[0].distance_to(eps[1])
    return 0.0


@dataclass
class EndInfo:
    connection: str | None          # PL/BW/SW/FL/... from the END-POINT record
    adjacent: str | None            # description of what the pipe joins
    adjacent_type: str | None
    weld_gap: float | None          # native units; gap modelled at this end
    is_ffw: bool = False            # meets a FIELD_FIT (WF / "field fit") weld
    is_sw: bool = False             # socket-weld end (pipe or mating fitting port)
    end_tag: str = ""               # printed cut-list end tag ("FFW", "SW", ...)


@dataclass
class BranchInfo:
    description: str | None
    bore: float | None
    nps: str
    distance_from_end1: float       # native units, along the pipe axis
    direction: str                  # compass/elevation direction of the branch


@dataclass
class CutPiece:
    label: str                      # e.g. "5A" = item-code 5, longest piece
    item_code: str | None
    description: str | None
    pipeline: str
    spool: str | None
    nps: str
    bore: float | None
    end1: Point
    end2: Point
    raw_length: float               # native units, |EP1-EP2|
    cut_length: float               # native units, after overrides/allowances
    length_source: str              # geometry | cut-piece-length | allowance
    direction: str
    end1_info: EndInfo | None = None
    end2_info: EndInfo | None = None
    branches: list[BranchInfo] = field(default_factory=list)
    uci: str | None = None
    comp_index: int | None = None   # position in doc.real_components(), for
    #                                 matching a pipe back to its drawn symbol

    def cut_length_text(self, units_coords: str) -> str:
        factor = coord_to_inch_factor(units_coords)
        return format_feet_inches(self.cut_length * factor)


def _end_info(
    pipe: Component,
    end: Point,
    comps: list[Component],
    graph: geometry.ConnectivityGraph,
    pipe_idx: int,
    tolerance: float,
    inch_factor: float,
) -> EndInfo:
    adjacent = None
    adjacent_type = None
    weld_gap = None
    is_ffw = False
    is_sw = (end.connection_type == "SW")

    # Walk through any weld/gap-coupling at this end to the real neighbour.
    for other_idx in sorted(graph.neighbours(pipe_idx)):
        other = comps[other_idx]
        touching_pts = [op for op in other.connection_points()
                        if end.distance_to(op) <= tolerance]
        if not touching_pts:
            continue
        if any(op.connection_type == "SW" for op in touching_pts):
            is_sw = True
        if classify(other.type) == "WELD":
            eps = other.end_points
            if len(eps) >= 2:
                gap = eps[0].distance_to(eps[1])
                weld_gap = gap if gap > 1e-9 else 0.0
            else:
                weld_gap = 0.0
            if _weld_category(other)[0] == "FFW":
                is_ffw = True
            if joint_from_skey(other.skey) == "SW" or "socket" in (other.description or "").lower():
                is_sw = True
            # Also check mating fitting on the far side of a zero/short weld record
            for far_idx in sorted(graph.neighbours(other_idx)):
                if far_idx == pipe_idx:
                    continue
                far = comps[far_idx]
                if classify(far.type) in ("WELD", "CONNECTION", "MESSAGE"):
                    continue
                if any(op.connection_type == "SW" for op in far.connection_points()
                       if any(op.distance_to(wp) <= tolerance for wp in other.connection_points())):
                    is_sw = True
                if joint_from_skey(far.skey) == "SW":
                    is_sw = True
            continue
        if _is_gap_coupling(other, inch_factor):
            eps = other.end_points
            weld_gap = eps[0].distance_to(eps[1])
            if _weld_category(other)[0] == "FFW":
                is_ffw = True
            if "socket" in (other.description or "").lower() or joint_from_skey(other.skey) == "SW":
                is_sw = True
            for far_idx in sorted(graph.neighbours(other_idx)):
                if far_idx == pipe_idx:
                    continue
                far = comps[far_idx]
                if classify(far.type) in ("WELD", "CONNECTION", "MESSAGE") or _is_gap_coupling(far, inch_factor):
                    continue
                if any(op.connection_type == "SW" for op in far.connection_points()
                       if any(op.distance_to(wp) <= tolerance for wp in eps)):
                    is_sw = True
                if joint_from_skey(far.skey) == "SW":
                    is_sw = True
            continue
        if joint_from_skey(other.skey) == "SW":
            is_sw = True
        if adjacent is None:
            adjacent = other.description or other.type
            adjacent_type = other.type
    return EndInfo(
        connection=end.connection_type,
        adjacent=adjacent,
        adjacent_type=adjacent_type,
        weld_gap=weld_gap,
        is_ffw=is_ffw,
        is_sw=is_sw,
    )


def _branches_on(
    pipe: Component, comps: list[Component], units_bore: str, tolerance: float
) -> list[BranchInfo]:
    eps = pipe.end_points
    if len(eps) < 2:
        return []
    a, b = eps[0].xyz, eps[1].xyz
    axis = geometry.sub(b, a)
    axis_len = geometry.length(axis)
    if axis_len < 1e-9:
        return []
    unit = geometry.normalize(axis)

    out: list[BranchInfo] = []
    for comp in comps:
        if classify(comp.type) != "OLET" or not comp.centre_points:
            continue
        centre = comp.centre_points[0].xyz
        t = geometry.dot(geometry.sub(centre, a), unit)
        if t < -tolerance or t > axis_len + tolerance:
            continue
        on_axis = geometry.add(a, geometry.scale(unit, t))
        if geometry.dist(on_axis, centre) > tolerance * 4:
            continue
        branch_pt = comp.branch1_points[0] if comp.branch1_points else None
        direction = "NONE"
        bore = comp.bore
        if branch_pt is not None:
            direction = geometry.direction_name(geometry.sub(branch_pt.xyz, centre))
            bore = branch_pt.bore if branch_pt.bore is not None else bore
        out.append(BranchInfo(
            description=comp.description,
            bore=bore,
            nps=format_nps(bore_to_nps(bore, units_bore)) if bore is not None else "?",
            distance_from_end1=max(t, 0.0),
            direction=direction,
        ))
    out.sort(key=lambda item: item.distance_from_end1)
    return out


def build_cutlist(
    doc: PcfDocument,
    *,
    extra_gap: float = 0.0,
    ffw_allow_in: float = 0.0,
    sw_pullback_in: float = 0.0,
) -> list[CutPiece]:
    """Compute cut pieces for every PIPE-class fabrication component.

    extra_gap: native-unit gap subtracted per end that has a zero-length
    WELD record (classic Isogen dialect). Leave at 0 when gaps are already
    modelled in the geometry (the default and the dominant dialect).
    ffw_allow_in: inches added to cut length for each end meeting a FIELD_FIT
    weld (independent of --ffw-as-shop), tagging that end "FFW".
    sw_pullback_in: inches subtracted from cut length for each socket-weld end
    (unless that end is already marked FFW), tagging that end "SW".
    """
    if ffw_allow_in < 0:
        raise ValueError("ffw_allow_in must be non-negative")
    if sw_pullback_in < 0:
        raise ValueError("sw_pullback_in must be non-negative")
    inch_factor = coord_to_inch_factor(doc.units_coords)
    tolerance = geometry.model_tolerance(doc)
    ffw_allow_native = ffw_allow_in / inch_factor if ffw_allow_in else 0.0
    sw_pullback_native = sw_pullback_in / inch_factor if sw_pullback_in else 0.0

    comps: list[Component] = []
    pipeline_of: list[str] = []
    for pipeline in doc.pipelines:
        for comp in pipeline.real_components():
            comps.append(comp)
            pipeline_of.append(pipeline.reference)

    graph = geometry.ConnectivityGraph(comps, tolerance)

    pieces: list[CutPiece] = []
    pipe_piece_by_idx: dict[int, CutPiece] = {}
    for idx, comp in enumerate(comps):
        if classify(comp.type) != "PIPE":
            continue
        eps = comp.end_points
        if len(eps) < 2:
            continue
        end1, end2 = eps[0], eps[1]
        raw_length = end1.distance_to(end2)

        length_source = "geometry"
        cut_length = raw_length

        override = comp.get("CUT-PIECE-LENGTH")
        if override is not None:
            try:
                cut_length = float(override.split()[0])
                length_source = "cut-piece-length"
            except (ValueError, IndexError):
                pass

        if length_source == "geometry":
            for allowance in comp.get_all("CUT-PIECE-ALLOWANCE"):
                tokens = allowance.split()
                if len(tokens) >= 2:
                    try:
                        cut_length += float(tokens[1])
                        length_source = "allowance"
                    except ValueError:
                        pass

        info1 = _end_info(comp, end1, comps, graph, idx, tolerance, inch_factor)
        info2 = _end_info(comp, end2, comps, graph, idx, tolerance, inch_factor)

        if extra_gap and length_source == "geometry":
            for info in (info1, info2):
                if info.weld_gap is not None and info.weld_gap <= 1e-9:
                    cut_length -= extra_gap
                    length_source = "geometry-minus-gap"

        if (ffw_allow_native or sw_pullback_native) and length_source != "cut-piece-length":
            adj_tags = []
            for info in (info1, info2):
                if ffw_allow_native and info.is_ffw:
                    cut_length += ffw_allow_native
                    info.end_tag = "FFW"
                    adj_tags.append("ffw")
                elif sw_pullback_native and info.is_sw:
                    cut_length = max(0.0, cut_length - sw_pullback_native)
                    info.end_tag = "SW"
                    adj_tags.append("sw")
                elif info.is_ffw:
                    info.end_tag = "FFW"
                elif info.is_sw:
                    info.end_tag = "SW"
            if adj_tags:
                if "ffw" in adj_tags and "sw" in adj_tags:
                    length_source = "ffw-allowance+sw-pullback"
                elif "ffw" in adj_tags:
                    length_source = "ffw-allowance"
                else:
                    length_source = "sw-pullback"

        bore = end1.bore if end1.bore is not None else comp.bore
        nps = format_nps(bore_to_nps(bore, doc.units_bore)) if bore is not None else "?"

        piece = CutPiece(
            label="",
            item_code=comp.item_code,
            description=comp.description,
            pipeline=pipeline_of[idx],
            spool=comp.get("SPOOL-IDENTIFIER"),
            nps=nps,
            bore=bore,
            end1=end1,
            end2=end2,
            raw_length=raw_length,
            cut_length=cut_length,
            length_source=length_source,
            direction=geometry.direction_name(geometry.sub(end2.xyz, end1.xyz)),
            end1_info=info1,
            end2_info=info2,
            branches=_branches_on(comp, comps, doc.units_bore, tolerance),
            uci=comp.uci,
            comp_index=idx,
        )
        pieces.append(piece)
        pipe_piece_by_idx[idx] = piece

    # Pulled bends (BEND with SKEY PB / PB+D): per PCF V15 §20, bend arc
    # length is added to pipe length rather than listed as a separate fitting.
    for idx, comp in enumerate(comps):
        if not is_pulled_bend(comp.type, comp.skey):
            continue
        eps = comp.end_points
        if len(eps) < 2:
            continue
        arc_len = pulled_bend_arc_length(comp, doc.units_coords, doc.units_bore)
        if arc_len <= 1e-9:
            continue
        adj_pipes = [n for n in sorted(graph.neighbours(idx)) if n in pipe_piece_by_idx]
        target_idx = next(
            (n for n in adj_pipes if pipe_piece_by_idx[n].item_code == comp.item_code),
            adj_pipes[0] if adj_pipes else None,
        )
        if target_idx is not None:
            target = pipe_piece_by_idx[target_idx]
            if target.length_source != "cut-piece-length":
                target.cut_length += arc_len
                if "pulled-bend" not in target.length_source:
                    target.length_source = f"{target.length_source}+pulled-bend"
        else:
            bore = comp.bore
            nps = format_nps(bore_to_nps(bore, doc.units_bore)) if bore is not None else "?"
            pieces.append(CutPiece(
                label="",
                item_code=comp.item_code,
                description=comp.description,
                pipeline=pipeline_of[idx],
                spool=comp.get("SPOOL-IDENTIFIER"),
                nps=nps,
                bore=bore,
                end1=eps[0],
                end2=eps[1],
                raw_length=arc_len,
                cut_length=arc_len,
                length_source="pulled-bend",
                direction=geometry.direction_name(geometry.sub(eps[1].xyz, eps[0].xyz)),
                uci=comp.uci,
                comp_index=idx,
            ))

    _assign_labels(pieces)
    return pieces


def _assign_labels(pieces: list[CutPiece]) -> None:
    """Label pieces '<item-code><letter>', letters longest-first per code."""
    by_code: dict[str, list[CutPiece]] = {}
    for piece in pieces:
        by_code.setdefault(piece.item_code or "?", []).append(piece)
    for code, group in by_code.items():
        ordered = sorted(group, key=lambda p: -p.cut_length)
        if len(ordered) == 1:
            ordered[0].label = code
            continue
        for n, piece in enumerate(ordered):
            suffix = _letter_suffix(n)
            piece.label = f"{code}{suffix}"


def _letter_suffix(n: int) -> str:
    letters = ""
    n += 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters
