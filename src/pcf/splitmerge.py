"""Splitting and merging PCF documents.

Split never mutates the source document: it returns new documents whose
components are re-parsed copies. A split point may land on a joint between
two components (the connection is severed there) or inside a PIPE (the pipe
is cut into two pieces with new END-POINTs at the cut).

Merge concatenates documents, reconciles the MATERIALS sections (re-coding
colliding ITEM-CODEs), and reports whether the merged models actually touch;
merging non-adjacent piping is allowed but warned about.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import geometry
from .model import AttrLine, Component, PcfDocument, Pipeline, Point
from .parser import parse_document, write_document

Vec3 = tuple[float, float, float]


class SplitError(ValueError):
    pass


class MergeError(ValueError):
    pass


@dataclass
class SplitResult:
    parts: list[PcfDocument]
    notes: list[str] = field(default_factory=list)


@dataclass
class MergeResult:
    document: PcfDocument
    warnings: list[str] = field(default_factory=list)
    item_code_remaps: dict[str, dict[str, str]] = field(default_factory=dict)


def _copy_document(doc: PcfDocument) -> PcfDocument:
    return parse_document(write_document(doc), source_path=doc.source_path)


def _format_coord(value: float) -> str:
    return f"{value:.4f}"


def _point_line(key: str, xyz: Vec3, bore: float | None, flags: tuple[str, ...]) -> str:
    parts = [f"    {key}"]
    parts.extend(_format_coord(v) for v in xyz)
    if bore is not None:
        parts.append(_format_coord(bore))
    parts.extend(flags)
    return "  ".join(parts)


def _split_pipe(comp: Component, cut: Vec3) -> tuple[Component, Component]:
    """Cut a PIPE component at a point on its axis into two pipes."""
    eps = comp.end_points
    end1, end2 = eps[0], eps[1]

    def clone_with_ends(a: Point | Vec3, b: Point | Vec3) -> Component:
        new = Component(type=comp.type)
        ep_index = 0
        for attr in comp.attributes:
            if attr.key == "END-POINT":
                source = a if ep_index == 0 else b
                if isinstance(source, Point):
                    new.attributes.append(AttrLine(attr.raw))
                else:
                    template = end1 if ep_index == 0 else end2
                    new.attributes.append(AttrLine(
                        _point_line("END-POINT", source, template.bore, template.flags)
                    ))
                ep_index += 1
            else:
                new.attributes.append(AttrLine(attr.raw))
        return new

    first = clone_with_ends(end1, cut)
    second = clone_with_ends(cut, end2)
    # The second pipe's first END-POINT template used end1's raw line; rebuild
    # it from the cut point explicitly.
    for attr in second.attributes:
        if attr.key == "END-POINT":
            attr.raw = _point_line("END-POINT", cut, end1.bore, end1.flags)
            break
    return first, second


def _point_on_pipe(comp: Component, point: Vec3, tolerance: float) -> Vec3 | None:
    """Return the projection of point onto the pipe axis if strictly inside."""
    eps = comp.end_points
    if len(eps) < 2:
        return None
    a, b = eps[0].xyz, eps[1].xyz
    axis = geometry.sub(b, a)
    axis_len = geometry.length(axis)
    if axis_len < tolerance:
        return None
    unit = geometry.normalize(axis)
    t = geometry.dot(geometry.sub(point, a), unit)
    if t <= tolerance or t >= axis_len - tolerance:
        return None
    on_axis = geometry.add(a, geometry.scale(unit, t))
    if geometry.dist(on_axis, point) > tolerance * 4:
        return None
    return on_axis


def split_document(
    doc: PcfDocument,
    cut_points: list[Vec3],
    *,
    tolerance: float | None = None,
) -> SplitResult:
    """Split a document at the given points into connected parts."""
    if not cut_points:
        raise SplitError("no cut points given")

    work = _copy_document(doc)
    tol = tolerance if tolerance is not None else geometry.model_tolerance(work)
    notes: list[str] = []

    # First pass: cut any pipes that a cut point lands inside.
    for cut in cut_points:
        for pipeline in work.pipelines:
            for pos, comp in enumerate(pipeline.components):
                if comp.is_connection_record:
                    continue
                on_axis = _point_on_pipe(comp, cut, tol)
                if on_axis is None:
                    continue
                first, second = _split_pipe(comp, on_axis)
                pipeline.components[pos:pos + 1] = [first, second]
                notes.append(
                    f"cut {comp.type} (item {comp.item_code or '?'}) at "
                    f"({on_axis[0]:.4f}, {on_axis[1]:.4f}, {on_axis[2]:.4f})"
                )
                break
            else:
                continue
            break

    comps: list[Component] = []
    owner: list[tuple[int, int]] = []  # (pipeline idx, component idx)
    for p_idx, pipeline in enumerate(work.pipelines):
        for c_idx, comp in enumerate(pipeline.components):
            if comp.is_connection_record:
                continue
            comps.append(comp)
            owner.append((p_idx, c_idx))

    graph = geometry.ConnectivityGraph(comps, tol)

    # Sever adjacency at every cut point using a cut plane: components near
    # the cut are classified to one side or the other along the joint axis,
    # and only edges crossing the plane are severed. (Pairwise severing would
    # isolate the short weld coupling that typically spans the joint.)
    for cut in cut_points:
        at_cut = geometry.components_at_point(comps, cut, tol * 4)
        if not at_cut:
            continue
        axis = _joint_axis(comps, at_cut, cut)
        side: dict[int, float] = {}
        for i in at_cut:
            pts = [p.xyz for p in comps[i].all_points()]
            centroid = (
                sum(p[0] for p in pts) / len(pts),
                sum(p[1] for p in pts) / len(pts),
                sum(p[2] for p in pts) / len(pts),
            )
            projection = geometry.dot(geometry.sub(centroid, cut), axis)
            if abs(projection) <= tol:
                # Spans the cut (the weld itself): use its first point.
                first = pts[0]
                projection = geometry.dot(geometry.sub(first, cut), axis) or -1.0
            side[i] = 1.0 if projection >= 0 else -1.0
        for i in at_cut:
            for j in list(graph.adjacency.get(i, ())):
                if j in side and side[j] != side[i]:
                    graph.adjacency[i].discard(j)
                    graph.adjacency[j].discard(i)

    groups = graph.connected_sets()
    if len(groups) == 1:
        raise SplitError(
            "cut points did not separate the model; verify each point sits on "
            "a joint between components or inside a pipe"
        )

    # Primary groups are the ones the cuts actually touched; any other group
    # (piping that was already disconnected in the source, floating
    # instruments, ...) rides along with the nearest primary group instead of
    # becoming its own file.
    touched: set[int] = set()
    for cut in cut_points:
        touched.update(geometry.components_at_point(comps, cut, tol * 4))
    primaries = [g for g in groups if g & touched]
    riders = [g for g in groups if not (g & touched)]
    if len(primaries) < 2:
        primaries = groups
        riders = []
    for rider in riders:
        best = min(primaries, key=lambda g: _group_distance(comps, rider, g))
        best |= rider
        notes.append(
            f"attached {len(rider)} already-disconnected component(s) to the "
            "nearest part"
        )
    groups = primaries
    notes.append(f"model separated into {len(groups)} parts")

    # Deterministic part order: by lowest component index in each group.
    groups.sort(key=min)

    parts: list[PcfDocument] = []
    for group in groups:
        part = PcfDocument(
            header_lines=list(work.header_lines),
            newline=work.newline,
            source_path=None,
        )
        part._had_trailing_newline = True  # type: ignore[attr-defined]
        keep = {owner[i] for i in group}
        kept_positions = {owner[i][0] for i in group}
        for p_idx, pipeline in enumerate(work.pipelines):
            if p_idx not in kept_positions:
                continue
            new_pipeline = Pipeline(
                reference=pipeline.reference,
                header_lines=[AttrLine(a.raw) for a in pipeline.header_lines],
                raw_line=pipeline.raw_line,
            )
            for c_idx, comp in enumerate(pipeline.components):
                if comp.is_connection_record or (p_idx, c_idx) in keep:
                    new_pipeline.components.append(Component(
                        type=comp.type,
                        attributes=[AttrLine(a.raw) for a in comp.attributes],
                    ))
            part.pipelines.append(new_pipeline)
        part.materials_lines = list(work.materials_lines)
        parts.append(part)

    return SplitResult(parts=parts, notes=notes)


def _joint_axis(comps: list[Component], at_cut: list[int], cut: Vec3) -> Vec3:
    """Direction of the pipe run through a cut point."""
    from .skeys import classify

    # Prefer the weld/coupling spanning the joint, then any two-ended
    # component whose end is at the cut.
    best: Vec3 | None = None
    for i in at_cut:
        comp = comps[i]
        eps = comp.end_points
        if len(eps) < 2:
            continue
        direction = geometry.normalize(geometry.sub(eps[1].xyz, eps[0].xyz))
        if direction == (0.0, 0.0, 0.0):
            continue
        if classify(comp.type) in ("WELD", "COUPLING"):
            return direction
        if best is None:
            best = direction
    return best if best is not None else (1.0, 0.0, 0.0)


def _group_distance(comps: list[Component], a: set[int], b: set[int]) -> float:
    pts_a = [p.xyz for i in a for p in comps[i].all_points()]
    pts_b = [p.xyz for i in b for p in comps[i].all_points()]
    if not pts_a or not pts_b:
        return float("inf")
    return min(geometry.dist(pa, pb) for pa in pts_a for pb in pts_b)


def _renumber_code(existing: set[str], code: str) -> str:
    try:
        candidate = int(code)
        while str(candidate) in existing:
            candidate += 1
        return str(candidate)
    except ValueError:
        n = 2
        while f"{code}-{n}" in existing:
            n += 1
        return f"{code}-{n}"


def merge_documents(docs: list[PcfDocument]) -> MergeResult:
    if len(docs) < 2:
        raise MergeError("need at least two documents to merge")

    warnings: list[str] = []

    base_units = docs[0].units_coords
    for doc in docs[1:]:
        if doc.units_coords != base_units:
            raise MergeError(
                f"UNITS-CO-ORDS mismatch: {base_units} vs {doc.units_coords} "
                f"({doc.source_path}); convert before merging"
            )
        if doc.units_bore != docs[0].units_bore:
            warnings.append(
                f"UNITS-BORE differs: {docs[0].units_bore} vs {doc.units_bore}"
            )

    merged = _copy_document(docs[0])
    materials: dict[str, str] = merged.materials_descriptions()
    remaps: dict[str, dict[str, str]] = {}

    for doc in docs[1:]:
        incoming = _copy_document(doc)
        remap: dict[str, str] = {}
        for code, desc in incoming.materials_descriptions().items():
            if code in materials:
                if materials[code].strip().lower() == desc.strip().lower():
                    continue  # identical item, share the code
                new_code = _renumber_code(set(materials), code)
                remap[code] = new_code
                materials[new_code] = desc
            else:
                materials[code] = desc

        if remap:
            remaps[doc.source_path or f"doc{docs.index(doc)}"] = remap
            for comp in incoming.all_components():
                code = comp.item_code
                if code in remap:
                    comp.set("ITEM-CODE", remap[code])

        merged.pipelines.extend(incoming.pipelines)

    # Rebuild the MATERIALS section deterministically.
    lines = ["MATERIALS"]
    def _sort_key(code: str):
        try:
            return (0, int(code), code)
        except ValueError:
            return (1, 0, code)
    for code in sorted(materials, key=_sort_key):
        lines.append(f"ITEM-CODE  {code}")
        if materials[code]:
            lines.append(f"    DESCRIPTION  {materials[code]}")
    merged.materials_lines = lines

    # Adjacency check: does each subsequent document touch the growing model?
    tol = geometry.model_tolerance(merged)
    placed = [docs[0]]
    for doc in docs[1:]:
        min_dist = _min_distance(placed, doc)
        if min_dist is None:
            warnings.append(f"{doc.source_path or 'document'}: no coordinates to check")
        elif min_dist > tol:
            warnings.append(
                f"NOT ADJACENT: {doc.source_path or 'document'} is "
                f"{min_dist:.3f} {merged.units_coords} from the rest of the merged model "
                f"(tolerance {tol:.3f}); the merged file will contain disconnected piping"
            )
        placed.append(doc)

    return MergeResult(document=merged, warnings=warnings, item_code_remaps=remaps)


def _min_distance(placed: list[PcfDocument], doc: PcfDocument) -> float | None:
    other_points = [
        p.xyz for d in placed for c in d.real_components() for p in c.connection_points()
    ]
    own_points = [p.xyz for c in doc.real_components() for p in c.connection_points()]
    if not other_points or not own_points:
        return None
    return min(geometry.dist(a, b) for a in own_points for b in other_points)
