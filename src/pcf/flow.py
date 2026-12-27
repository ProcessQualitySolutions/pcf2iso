"""Native PCF flow-direction extraction (PCF Reference Guide V13/V15).

The Hexagon/ISOGEN PCF specification encodes flow direction in two standard
ways (and one common CAD exporter dialect):

1. Standalone ``FLOW-ARROW`` information item (V15 §17 Other Information
   Items):
       FLOW-ARROW
           CO-ORDS  X Y Z [bore]
           SKEY  FLOW
           FLOW  1 | 2 | 3
   Placed on a pipeline component (typically a PIPE). ``FLOW 1`` means flow
   runs from the host component's first ``END-POINT`` to its second;
   ``FLOW 2`` is the reverse; ``FLOW 3`` is bi-directional.

2. Component-level ``FLOW`` attribute (V15 §11 Allowable Attributes &
   component sheets for VALVE, VALVE-ANGLE, SAFETY-DISC, FILTER*, TRAP*,
   INSTRUMENT*, MISC-COMPONENT*, MULTI-PORT-COMPONENT, and optionally PIPE):
       FLOW  1 | 2 | 3
   With the same 1 / 2 / 3 semantics relative to the component's own
   ``END-POINT`` ordering.

3. Exporter ``MISC-COMPONENT`` flow-arrow annotations that explicitly carry a
   ``FLOW 1|2|3`` attribute (resolved against the host pipe when zero-length).
   Annotations with zero length and no ``FLOW`` attribute carry no direction
   information and are ignored.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import geometry
from .model import Component, PcfDocument
from .skeys import classify, is_annotation_symbol

Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class FlowArrow:
    """One resolved native PCF flow-direction indicator."""

    point: Vec3                 # 3D placement point (native coordinates)
    direction: Vec3             # unit 3D vector in flow direction (axis for mode 3)
    mode: int                   # 1 = EP1->EP2, 2 = EP2->EP1, 3 = bidirectional
    source: str                 # "flow-arrow" | "component-flow"
    pipeline: str = ""
    component_type: str = ""
    skey: str | None = None
    host_start: Vec3 | None = None
    host_end: Vec3 | None = None
    inline: bool = True         # True = draw on pipe centerline; False = offset parallel
    component_index: int | None = None  # index in doc.real_components() if component-flow


def _component_segments(comp: Component) -> list[tuple[Vec3, Vec3]]:
    """Ordered 3D centerline segments of a component in EP1 -> EP2 order."""
    eps = comp.end_points
    if len(eps) < 2:
        return []
    cls = classify(comp.type)
    cps = comp.centre_points
    if cls == "ELBOW" and cps:
        chain = [eps[0].xyz, *(cp.xyz for cp in cps), eps[1].xyz]
        return [
            (a, b) for a, b in zip(chain, chain[1:])
            if geometry.dist(a, b) > 1e-6
        ]
    if cps:
        c = cps[0].xyz
        d1 = geometry.sub(c, eps[0].xyz)
        d2 = geometry.sub(eps[1].xyz, c)
        if geometry.length(d1) > 1e-6 and geometry.length(d2) > 1e-6:
            if geometry.dot(geometry.normalize(d1), geometry.normalize(d2)) < 0.9:
                # Angle body (VALVE-ANGLE, FILTER-ANGLE, etc.): two legs in flow order.
                return [(eps[0].xyz, c), (c, eps[1].xyz)]
    if geometry.dist(eps[0].xyz, eps[1].xyz) > 1e-6:
        return [(eps[0].xyz, eps[1].xyz)]
    return []


def _find_host_segment(
    point: Vec3,
    candidates: list[tuple[Component, str]],
    tolerance: float,
    *,
    preferred_pipeline: str | None = None,
    master_id: str | None = None,
) -> tuple[Vec3, Vec3] | None:
    """Find the host segment (ordered EP1->EP2) containing ``point``."""
    if master_id:
        for comp, _ref in candidates:
            cid = (comp.get("COMPONENT-IDENTIFIER") or "").strip()
            if cid and cid == master_id:
                segs = _component_segments(comp)
                if segs:
                    return min(
                        segs,
                        key=lambda s: geometry.point_segment_distance(point, s[0], s[1]),
                    )

    host_tol = tolerance * 4.0
    best: tuple[tuple[int, int, float], tuple[Vec3, Vec3]] | None = None
    for comp, ref in candidates:
        segs = _component_segments(comp)
        if not segs:
            continue
        same_pipe = 0 if (preferred_pipeline is not None and ref == preferred_pipeline) else 1
        is_pipe = 0 if classify(comp.type) == "PIPE" else 1
        for a, b in segs:
            d = geometry.point_segment_distance(point, a, b)
            if d > host_tol:
                continue
            rank = (same_pipe, is_pipe, d)
            if best is None or rank < best[0]:
                best = (rank, (a, b))
    return best[1] if best is not None else None


def _direction_for_mode(start: Vec3, end: Vec3, mode: int) -> Vec3:
    axis = geometry.normalize(geometry.sub(end, start))
    return geometry.scale(axis, -1.0) if mode == 2 else axis


def derive_flow_arrows(doc: PcfDocument) -> list[FlowArrow]:
    """Extract all native PCF flow-direction indicators from ``doc``.

    Returns resolved ``FlowArrow`` entries in document order. Standalone
    ``FLOW-ARROW`` records whose coordinates do not lie on any component in
    ``doc`` (for example, copied onto another sheet after a split) are skipped.
    """
    tol = geometry.model_tolerance(doc)
    materials = doc.materials_descriptions()

    real_entries: list[tuple[Component, str]] = []
    real_index: dict[int, int] = {}
    for pipeline in doc.pipelines:
        for comp in pipeline.real_components():
            real_index[id(comp)] = len(real_entries)
            real_entries.append((comp, pipeline.reference))

    arrows: list[FlowArrow] = []

    for pipeline in doc.pipelines:
        ref = pipeline.reference
        for comp in pipeline.components:
            t_upper = comp.type.upper().replace("_", "-")

            # 1. Standard standalone FLOW-ARROW information item (V15 §17).
            if t_upper == "FLOW-ARROW":
                raw_flow = comp.get("FLOW")
                if raw_flow is not None:
                    mode = comp.flow
                    if mode is None:
                        continue  # explicitly invalid FLOW value
                else:
                    mode = 1  # default when FLOW omitted on an explicit FLOW-ARROW

                eps = comp.end_points
                if len(eps) >= 2 and eps[0].distance_to(eps[1]) > 1e-6:
                    a, b = eps[0].xyz, eps[1].xyz
                    arrows.append(FlowArrow(
                        point=geometry.midpoint(a, b),
                        direction=_direction_for_mode(a, b, mode),
                        mode=mode,
                        source="flow-arrow",
                        pipeline=ref,
                        component_type=comp.type,
                        skey=comp.skey or "FLOW",
                        host_start=a,
                        host_end=b,
                        inline=True,
                    ))
                    continue

                cos = comp.co_ords
                if not cos:
                    continue
                pt = cos[0].xyz
                master_id = (comp.get("MASTER-COMPONENT-IDENTIFIER") or "").strip() or None
                seg = _find_host_segment(
                    pt, real_entries, tol,
                    preferred_pipeline=ref, master_id=master_id,
                )
                if seg is None:
                    continue
                a, b = seg
                arrows.append(FlowArrow(
                    point=pt,
                    direction=_direction_for_mode(a, b, mode),
                    mode=mode,
                    source="flow-arrow",
                    pipeline=ref,
                    component_type=comp.type,
                    skey=comp.skey or "FLOW",
                    host_start=a,
                    host_end=b,
                    inline=True,
                ))
                continue

            # 2. Component-level FLOW attribute (V15 §11 & component sheets).
            if comp.is_connection_record:
                continue
            mode = comp.flow
            if mode is None:
                continue

            desc = comp.description or materials.get(comp.item_code or "", "")
            is_annot = is_annotation_symbol(comp.type, desc, comp.skey)
            segs = _component_segments(comp)

            if not segs:
                # Zero-length MISC-COMPONENT flow arrow carrying explicit FLOW 1|2|3.
                pts = comp.co_ords or comp.centre_points or comp.end_points
                if not pts:
                    continue
                pt = pts[0].xyz
                master_id = (comp.get("MASTER-COMPONENT-IDENTIFIER") or "").strip() or None
                other_entries = [(c, r) for c, r in real_entries if c is not comp]
                seg = _find_host_segment(
                    pt, other_entries, tol,
                    preferred_pipeline=ref, master_id=master_id,
                )
                if seg is None:
                    continue
                a, b = seg
                arrows.append(FlowArrow(
                    point=pt,
                    direction=_direction_for_mode(a, b, mode),
                    mode=mode,
                    source="component-flow",
                    pipeline=ref,
                    component_type=comp.type,
                    skey=comp.skey,
                    host_start=a,
                    host_end=b,
                    inline=True,
                    component_index=real_index.get(id(comp)),
                ))
                continue

            # Pick the longest segment (for angle bodies, avoids tiny inlet stubs).
            a, b = max(segs, key=lambda s: geometry.dist(s[0], s[1]))
            mid = (
                comp.centre_points[0].xyz
                if (len(segs) == 1 and comp.centre_points)
                else geometry.midpoint(a, b)
            )
            cls = classify(comp.type)
            inline = (cls == "PIPE") or is_annot
            arrows.append(FlowArrow(
                point=mid,
                direction=_direction_for_mode(a, b, mode),
                mode=mode,
                source="component-flow",
                pipeline=ref,
                component_type=comp.type,
                skey=comp.skey,
                host_start=a,
                host_end=b,
                inline=inline,
                component_index=real_index.get(id(comp)),
            ))

    return arrows
