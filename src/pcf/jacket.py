"""Jacketed piping support: core + outer jacket PCF on a single isometric sheet.

Follows the jacketed-spool convention:
- Reads ONLY pipeline 0 of the jacket PCF (ignoring any second pipeline copy of
  the core, such as a ``*-CORE-REF`` pipeline).
- Projects jacket components onto the core's (possibly NTS-warped) centreline
  layout so the shaded jacket band, tapered caps, and filled olet wedges align
  cleanly under the core piping.
- Groups connected jacket runs into sections and derives consecutive
  ``OLET C-C`` dimensions along each section (no jacket pipe/cap lengths, since
  jacket detail drawings carry those).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

from . import geometry
from .model import Component, PcfDocument
from .parser import load as load_pcf
from .skeys import classify
from .units import coord_to_inch_factor, format_feet_inches

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]

JACKET_FILL_RGB = (250, 196, 140)
JACKET_EDGE_RGB = (205, 130, 60)
JACKET_OLET_RGB = (40, 40, 40)
JACKET_BAND_MM = 3.2
JACKET_CAP_NOSE_MM = 1.5
JACKET_OLET_LEN_MM = 3.8
JACKET_OLET_HALF_MM = 1.3


def load_jacket_document(path: str | Path) -> PcfDocument:
    """Load a jacket PCF and keep ONLY pipeline 0 (ignoring any core-ref copy)."""
    full = load_pcf(path)
    if not full.pipelines:
        raise ValueError(f"jacket PCF contains no pipelines: {path}")
    return PcfDocument(
        header_lines=list(full.header_lines),
        pipelines=[full.pipelines[0]],
        materials_lines=list(full.materials_lines),
        newline=full.newline,
        source_path=full.source_path,
    )


def _seg_dist3(p: Vec3, a: Vec3, b: Vec3) -> tuple[float, float]:
    """Return (distance, parameter t in [0, 1]) from 3D point p to segment a-b."""
    ab = geometry.sub(b, a)
    ab2 = geometry.dot(ab, ab)
    if ab2 < 1e-12:
        return geometry.dist(p, a), 0.0
    t = max(0.0, min(1.0, geometry.dot(geometry.sub(p, a), ab) / ab2))
    proj = geometry.add(a, geometry.scale(ab, t))
    return geometry.dist(p, proj), t


def _core_segments_3d(core_comps: list[tuple[Component, str]]) -> list[tuple[Vec3, Vec3]]:
    segs: list[tuple[Vec3, Vec3]] = []
    for comp, _ref in core_comps:
        ctype = classify(comp.type)
        if ctype in ("CONNECTION", "MESSAGE", "WELD", "GASKET", "BOLT", "OLET"):
            continue
        eps = comp.end_points
        if len(eps) >= 2:
            if ctype in ("ELBOW", "TEE") and comp.centre_points:
                c = comp.centre_points[0].xyz
                for ep in eps:
                    if geometry.dist(ep.xyz, c) > 1e-6:
                        segs.append((ep.xyz, c))
                for bp in comp.branch1_points:
                    if geometry.dist(bp.xyz, c) > 1e-6:
                        segs.append((c, bp.xyz))
            else:
                segs.append((eps[0].xyz, eps[-1].xyz))
    return segs


def make_jacket_projector(
    projector,
    core_comps: list[tuple[Component, str]],
) -> Callable[[Vec3], Vec2]:
    """Map any 3D point along the jacket onto the core's NTS-warped page layout."""
    core_segs = _core_segments_3d(core_comps)
    if not core_segs:
        return lambda p: projector.page(p)

    # Pre-project endpoints once so linear interpolation follows the core NTS warp.
    page_segs = [(a, b, projector.page(a), projector.page(b)) for a, b in core_segs]

    def project(loc: Vec3) -> Vec2:
        best_d = float("inf")
        best_pt: Vec2 | None = None
        for a, b, pa, pb in page_segs:
            d, t = _seg_dist3(loc, a, b)
            if d < best_d:
                best_d = d
                best_pt = (pa[0] + (pb[0] - pa[0]) * t, pa[1] + (pb[1] - pa[1]) * t)
        if best_pt is not None and best_d <= 6.0:
            return best_pt
        return projector.page(loc)

    return project


def jacket_sections(jdoc: PcfDocument) -> list[dict]:
    """Group connected jacket pipe/cap runs and attach their olets."""
    comps = jdoc.real_components()
    tol = geometry.model_tolerance(jdoc)
    body_indices = [
        i for i, c in enumerate(comps)
        if classify(c.type) in ("PIPE", "CAP", "ELBOW", "TEE", "REDUCER")
        and len(c.end_points) >= 2
    ]
    if not body_indices:
        return []

    body_comps = [comps[i] for i in body_indices]
    graph = geometry.ConnectivityGraph(body_comps, max(tol, 0.25))
    groups = graph.connected_sets()
    olets = [c for c in comps if classify(c.type) == "OLET" and c.centre_points]

    sections: list[dict] = []
    for grp in groups:
        sec_comps = [body_comps[i] for i in grp]
        segs = [(c.end_points[0].xyz, c.end_points[-1].xyz) for c in sec_comps]
        sec_olets = []
        for o in olets:
            oc = o.centre_points[0].xyz
            if any(_seg_dist3(oc, a, b)[0] <= max(tol * 4, 0.5) for a, b in segs):
                sec_olets.append(o)
        sections.append({"components": sec_comps, "olets": sec_olets})
    return sections


def jacket_olet_dimensions(jdoc: PcfDocument) -> list[tuple[Vec3, Vec3, str]]:
    """Consecutive olet centre-to-centre dimensions along each jacket section."""
    inch_factor = coord_to_inch_factor(jdoc.units_coords)
    dims: list[tuple[Vec3, Vec3, str]] = []
    for sec in jacket_sections(jdoc):
        ols = sec["olets"]
        if len(ols) < 2:
            continue
        pts = [o.centre_points[0].xyz for o in ols]
        # Axis from the farthest pair of olets in the section
        p0, p1 = pts[0], pts[-1]
        best_span = -1.0
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                d = geometry.dist(pts[i], pts[j])
                if d > best_span:
                    best_span = d
                    p0, p1 = pts[i], pts[j]
        if best_span < 0.05:
            continue
        axis = geometry.normalize(geometry.sub(p1, p0))
        ordered = sorted(pts, key=lambda pt: geometry.dot(geometry.sub(pt, p0), axis))
        for a, b in zip(ordered, ordered[1:]):
            dist_in = geometry.dist(a, b) * inch_factor
            if dist_in > 0.05:
                dims.append((a, b, f"{format_feet_inches(dist_in)} OLET C-C"))
    return dims


def _unit2(dx: float, dy: float) -> Vec2:
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else (0.0, 0.0)


def draw_jacket_underlay(
    canvas,
    projector,
    core_comps: list[tuple[Component, str]],
    jdoc: PcfDocument,
) -> dict[int, Vec2]:
    """Draw shaded jacket bands, tapered caps, and filled olet wedges UNDER core piping.

    Returns a dict mapping jacket component index (in ``jdoc.real_components()``)
    to its page anchor for optional BOM callouts.
    """
    jcomps = jdoc.real_components()
    if not jcomps:
        return {}

    jproj = make_jacket_projector(projector, core_comps)
    tol = max(geometry.model_tolerance(jdoc), 0.25)
    # Count endpoint degrees across jacket pipe/cap bodies so we know which cap end is wide vs nose.
    pipe_pts: list[Vec3] = []
    for c in jcomps:
        if classify(c.type) in ("PIPE", "ELBOW", "TEE", "REDUCER"):
            pipe_pts.extend(ep.xyz for ep in c.end_points)

    pdf = canvas.pdf
    anchors: dict[int, Vec2] = {}
    half_w = JACKET_BAND_MM / 2.0
    nose_half = JACKET_CAP_NOSE_MM / 2.0

    with pdf.local_context():
        pdf.set_fill_color(*JACKET_FILL_RGB)
        pdf.set_draw_color(*JACKET_EDGE_RGB)
        pdf.set_line_width(0.18 * canvas.line_weight_scale)

        # 1. Jacket pipes (shaded band)
        for idx, comp in enumerate(jcomps):
            if classify(comp.type) != "PIPE" or len(comp.end_points) < 2:
                continue
            a = jproj(comp.end_points[0].xyz)
            b = jproj(comp.end_points[-1].xyz)
            ux, uy = _unit2(b[0] - a[0], b[1] - a[1])
            if ux == 0.0 and uy == 0.0:
                continue
            nx, ny = -uy * half_w, ux * half_w
            poly = [
                (a[0] + nx, a[1] + ny),
                (b[0] + nx, b[1] + ny),
                (b[0] - nx, b[1] - ny),
                (a[0] - nx, a[1] - ny),
            ]
            pdf.polygon(poly, style="DF")
            canvas.segments.append((poly[0], poly[1]))
            canvas.segments.append((poly[3], poly[2]))
            anchors[idx] = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)

        # 2. Jacket tapered caps
        for idx, comp in enumerate(jcomps):
            if classify(comp.type) != "CAP" or len(comp.end_points) < 2:
                continue
            ep0, ep1 = comp.end_points[0].xyz, comp.end_points[-1].xyz
            d0 = min((geometry.dist(ep0, p) for p in pipe_pts), default=999.0)
            d1 = min((geometry.dist(ep1, p) for p in pipe_pts), default=999.0)
            wide_3d, nose_3d = (ep0, ep1) if d0 <= d1 else (ep1, ep0)
            a = jproj(wide_3d)
            b = jproj(nose_3d)
            ux, uy = _unit2(b[0] - a[0], b[1] - a[1])
            if ux == 0.0 and uy == 0.0:
                continue
            nx, ny = -uy, ux
            poly = [
                (a[0] + nx * half_w, a[1] + ny * half_w),
                (b[0] + nx * nose_half, b[1] + ny * nose_half),
                (b[0] - nx * nose_half, b[1] - ny * nose_half),
                (a[0] - nx * half_w, a[1] - ny * half_w),
            ]
            pdf.polygon(poly, style="DF")
            anchors[idx] = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)

        # 3. Jacket olet filled wedges
        pdf.set_fill_color(*JACKET_OLET_RGB)
        pdf.set_draw_color(*JACKET_OLET_RGB)
        for idx, comp in enumerate(jcomps):
            if classify(comp.type) != "OLET" or not comp.centre_points:
                continue
            c3 = comp.centre_points[0].xyz
            c2 = jproj(c3)
            if comp.branch1_points:
                b3 = comp.branch1_points[0].xyz
                bdir = geometry.normalize(geometry.sub(b3, c3))
                # Project branch direction using the isometric projector
                p0 = projector.page(c3)
                p1 = projector.page(geometry.add(c3, geometry.scale(bdir, 10.0)))
                bx, by = _unit2(p1[0] - p0[0], p1[1] - p0[1])
            else:
                bx, by = (0.0, -1.0)
            if bx == 0.0 and by == 0.0:
                bx, by = (0.0, -1.0)
            nbx, nby = -by, bx
            base = (c2[0] + bx * half_w, c2[1] + by * half_w)
            apex = (base[0] + bx * JACKET_OLET_LEN_MM, base[1] + by * JACKET_OLET_LEN_MM)
            tri = [
                (base[0] + nbx * JACKET_OLET_HALF_MM, base[1] + nby * JACKET_OLET_HALF_MM),
                (base[0] - nbx * JACKET_OLET_HALF_MM, base[1] - nby * JACKET_OLET_HALF_MM),
                apex,
            ]
            pdf.polygon(tri, style="F")
            canvas.segments.append((base, apex))
            anchors[idx] = apex

    return anchors
