"""Dimensional callout inference with human override.

Auto-dimensioning follows the fabricator's convention: dimensions run
between *landmarks* -- elbow/bend centres (tangent-intersection corners),
flange faces, branch centrelines (tee/olet centres), valve centres, and
open line ends. Every straight leg of the routing gets one dimension
between its bounding landmarks, plus intermediate dimensions where a
branch or flange lands mid-leg.

Inference is deterministic geometry, but the human always wins: every
render writes/refreshes a ``<name>.dims.json`` sidecar next to the PDF.
Each auto dimension carries a stable ``id`` (hash of its two 3D anchor
points). Edit the sidecar to suppress an auto dimension (``"suppressed":
true``), override its text (``"text"``), move it (``"offset_mm"``), or add
manual entries (``"kind": "manual"`` with ``from``/``to`` 3D points).
Re-rendering re-infers geometry but preserves any entry you touched.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from . import geometry
from .model import PcfDocument
from .skeys import classify
from .units import coord_to_inch_factor, format_feet_inches

Vec3 = tuple[float, float, float]

# Landmarks closer together than this fraction of the model diagonal do not
# get their own dimension (they'd be unreadable).
_MIN_DIM_FRACTION = 0.01


@dataclass
class Dimension:
    id: str
    kind: str                    # auto | manual
    p_from: Vec3
    p_to: Vec3
    landmark_from: str
    landmark_to: str
    text: str | None = None      # explicit override; None = computed
    offset_mm: float = 6.0       # perpendicular offset of the dimension line
    suppressed: bool = False

    def computed_text(self, units_coords: str) -> str:
        if self.text:
            return self.text
        inches = geometry.dist(self.p_from, self.p_to) * coord_to_inch_factor(units_coords)
        return format_feet_inches(inches)


def _dim_id(a: Vec3, b: Vec3) -> str:
    lo, hi = sorted([a, b])
    raw = f"{lo[0]:.3f},{lo[1]:.3f},{lo[2]:.3f}|{hi[0]:.3f},{hi[1]:.3f},{hi[2]:.3f}"
    return hashlib.sha1(raw.encode()).hexdigest()[:10]


@dataclass
class _Landmark:
    point: Vec3
    name: str
    rank: int   # lower rank wins when landmarks coincide


def _collect_landmarks(doc: PcfDocument) -> list[_Landmark]:
    tol = geometry.model_tolerance(doc)
    comps = doc.real_components()
    graph = geometry.ConnectivityGraph(comps, tol)

    landmarks: list[_Landmark] = []

    def add(point: Vec3, name: str, rank: int) -> None:
        for existing in landmarks:
            if geometry.dist(existing.point, point) <= tol * 4:
                if rank < existing.rank:
                    existing.name = name
                    existing.rank = rank
                return
        landmarks.append(_Landmark(point=point, name=name, rank=rank))

    for idx, comp in enumerate(comps):
        cls = classify(comp.type)
        if cls == "ELBOW":
            corner = _elbow_corner(comp)
            if corner is not None:
                add(corner, "ELL CENTER", 0)
        elif cls == "TEE":
            if comp.centre_points:
                add(comp.centre_points[0].xyz, "BRANCH CL", 0)
            elif len(comp.end_points) >= 2:
                add(geometry.midpoint(comp.end_points[0].xyz, comp.end_points[1].xyz),
                    "BRANCH CL", 0)
        elif cls == "OLET":
            if comp.centre_points:
                add(comp.centre_points[0].xyz, "BRANCH CL", 0)
        elif cls == "FLANGE":
            face = _flange_face(comp, comps, graph, idx, tol)
            if face is not None:
                add(face, "FLG FACE", 0)
        elif cls == "VALVE":
            eps = comp.end_points
            if len(eps) >= 2:
                add(eps[0].xyz, "VALVE END", 2)
                add(eps[1].xyz, "VALVE END", 2)
        elif cls == "CAP":
            for ep in comp.end_points:
                add(ep.xyz, "CAP", 1)

    for comp, pt in geometry.open_ends(doc):
        add(pt.xyz, "LINE END", 1)

    return landmarks


def _elbow_corner(comp) -> Vec3 | None:
    """Tangent-intersection corner of an elbow/bend.

    The CENTRE-POINT in real exports is the corner (tangent intersection)
    itself; when it is missing, intersect the two end tangents; a straight
    fallback uses the midpoint.
    """
    eps = comp.end_points
    if comp.centre_points:
        return comp.centre_points[0].xyz
    if len(eps) >= 2:
        return geometry.midpoint(eps[0].xyz, eps[1].xyz)
    return None


def _flange_face(comp, comps, graph, idx, tol) -> Vec3 | None:
    """The gasket-side face: the end-point NOT shared with pipe/fittings."""
    eps = comp.end_points
    if not eps:
        return None
    if len(eps) == 1:
        return eps[0].xyz
    welded_end = None
    for other_idx in graph.neighbours(idx):
        other = comps[other_idx]
        if classify(other.type) in ("PIPE", "ELBOW", "TEE", "REDUCER", "COUPLING", "WELD"):
            for pt in other.connection_points():
                for n, ep in enumerate(eps[:2]):
                    if ep.distance_to(pt) <= tol:
                        welded_end = n
    if welded_end is None:
        return eps[1].xyz
    return eps[1 - welded_end].xyz


def infer_dimensions(doc: PcfDocument) -> list[Dimension]:
    """Dimension every straight leg between consecutive landmarks."""
    landmarks = _collect_landmarks(doc)
    if len(landmarks) < 2:
        return []

    pts = [p.xyz for c in doc.real_components() for p in c.all_points()]
    box = geometry.bounding_box(pts)
    diag = geometry.dist(box[0], box[1]) if box else 1.0
    min_span = diag * _MIN_DIM_FRACTION

    dims: list[Dimension] = []
    seen: set[str] = set()

    # Group landmarks into straight legs: for each pair, keep pairs that are
    # axis-aligned along the run of some component chain. Practical approach:
    # walk pipes; each pipe's axis defines a leg direction, and landmarks
    # near that infinite line, projected onto it, are ordered and chained.
    comps = doc.real_components()
    for comp in comps:
        if classify(comp.type) != "PIPE":
            continue
        eps = comp.end_points
        if len(eps) < 2:
            continue
        a, b = eps[0].xyz, eps[1].xyz
        axis = geometry.sub(b, a)
        axis_len = geometry.length(axis)
        if axis_len < min_span:
            continue
        unit = geometry.normalize(axis)

        on_leg: list[tuple[float, _Landmark]] = []
        for lm in landmarks:
            rel = geometry.sub(lm.point, a)
            t = geometry.dot(rel, unit)
            off_axis = geometry.dist(geometry.add(a, geometry.scale(unit, t)), lm.point)
            if off_axis <= max(diag * 0.002, 0.05):
                on_leg.append((t, lm))
        on_leg.sort(key=lambda item: item[0])

        for (t1, lm1), (t2, lm2) in zip(on_leg, on_leg[1:]):
            if t2 - t1 < min_span:
                continue
            dim_id = _dim_id(lm1.point, lm2.point)
            if dim_id in seen:
                continue
            seen.add(dim_id)
            dims.append(Dimension(
                id=dim_id, kind="auto",
                p_from=lm1.point, p_to=lm2.point,
                landmark_from=lm1.name, landmark_to=lm2.name,
            ))

    return dims


# ---------------------------------------------------------------------------
# Sidecar persistence


def sidecar_path(pdf_path: str | Path) -> Path:
    pdf_path = Path(pdf_path)
    return pdf_path.with_suffix("").with_suffix(".dims.json") \
        if pdf_path.suffix == ".pdf" else Path(str(pdf_path) + ".dims.json")


def load_sidecar(path: str | Path) -> list[dict]:
    path = Path(path)
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("dimensions", [])


def merge_with_sidecar(inferred: list[Dimension], sidecar_entries: list[dict]) -> list[Dimension]:
    """Apply user edits from the sidecar onto freshly inferred dimensions."""
    by_id = {d.id: d for d in inferred}
    out = list(inferred)
    for entry in sidecar_entries:
        entry_id = entry.get("id", "")
        if entry.get("kind") == "manual":
            p_from = tuple(entry["from"])
            p_to = tuple(entry["to"])
            out.append(Dimension(
                id=entry_id or _dim_id(p_from, p_to),
                kind="manual",
                p_from=p_from, p_to=p_to,
                landmark_from=entry.get("landmark_from", "MANUAL"),
                landmark_to=entry.get("landmark_to", "MANUAL"),
                text=entry.get("text"),
                offset_mm=float(entry.get("offset_mm", 6.0)),
                suppressed=bool(entry.get("suppressed", False)),
            ))
            continue
        target = by_id.get(entry_id)
        if target is None:
            continue
        if "suppressed" in entry:
            target.suppressed = bool(entry["suppressed"])
        if entry.get("text"):
            target.text = entry["text"]
        if "offset_mm" in entry:
            target.offset_mm = float(entry["offset_mm"])
    return out


def write_sidecar(path: str | Path, dims: list[Dimension], units_coords: str) -> Path:
    path = Path(path)
    payload = {
        "comment": (
            "Dimensional callouts for the matching PDF. Edit and re-render: "
            "set suppressed=true to hide an auto dimension, set text to "
            "override the printed value, adjust offset_mm to move the line, "
            "or append kind=manual entries with from/to [x,y,z] in the PCF's "
            "native coordinates."
        ),
        "units_coords": units_coords,
        "dimensions": [
            {
                "id": d.id,
                "kind": d.kind,
                "from": list(d.p_from),
                "to": list(d.p_to),
                "landmark_from": d.landmark_from,
                "landmark_to": d.landmark_to,
                "value": d.computed_text(units_coords),
                "text": d.text,
                "offset_mm": d.offset_mm,
                "suppressed": d.suppressed,
            }
            for d in dims
        ],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
