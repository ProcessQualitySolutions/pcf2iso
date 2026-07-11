"""pcf - parse, edit, split, merge, and render Piping Component Files.

Flat public API; scripts and agents should import from here.
"""

from .cutlist import BranchInfo, CutPiece, EndInfo, build_cutlist
from .dims import (
    Dimension,
    infer_dimensions,
    load_sidecar,
    merge_with_sidecar,
    sidecar_path,
    write_sidecar,
)
from .geometry import ConnectivityGraph, bounding_box, model_tolerance, open_ends
from .model import AttrLine, Component, PcfDocument, Pipeline, Point, parse_point
from .parser import load, parse_document, save, write_document
from .project import (
    ProjectConfig,
    archive_file,
    drawings_dir_for,
    find_project_root,
    init_project,
    load_config,
    log_to_wiki,
    save_config,
    working_dir_for,
)
from .render import (
    BomLine,
    Callout,
    RenderOptions,
    RenderResult,
    WeldPosition,
    render_pdf,
)
from .skeys import classify, connection_from_skey, joint_from_skey, valve_subtype
from .tracking import (
    DEFAULT_RECONCILE_TOLERANCE,
    MAP_ITEM_ID_COLUMN,
    AddedWeld,
    CarriedWeld,
    MapItem,
    RecordMatch,
    RecordResult,
    ReconcileResult,
    RemovedWeld,
    match_map_items,
    reconcile_welds,
)
from .splitmerge import (
    MergeError,
    MergeResult,
    SplitError,
    SplitResult,
    merge_documents,
    split_document,
)
from .units import (
    bore_to_inch,
    bore_to_nps,
    coord_to_inch_factor,
    coord_to_mm_factor,
    format_feet_inches,
    format_nps,
)
from .welds import Weld, derive_welds

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_RECONCILE_TOLERANCE", "MAP_ITEM_ID_COLUMN",
    "AddedWeld", "AttrLine", "BomLine", "BranchInfo", "Callout",
    "CarriedWeld", "Component", "ConnectivityGraph", "CutPiece",
    "Dimension", "EndInfo", "MapItem", "MergeError", "MergeResult",
    "PcfDocument", "Pipeline", "Point", "ProjectConfig", "RecordMatch",
    "RecordResult", "ReconcileResult", "RemovedWeld", "RenderOptions",
    "RenderResult", "SplitError", "SplitResult", "Weld", "WeldPosition",
    "archive_file", "bore_to_inch", "bore_to_nps", "bounding_box",
    "build_cutlist", "classify", "connection_from_skey",
    "coord_to_inch_factor", "coord_to_mm_factor", "derive_welds",
    "drawings_dir_for", "find_project_root", "format_feet_inches",
    "format_nps", "infer_dimensions", "init_project", "joint_from_skey",
    "load", "load_config", "load_sidecar", "log_to_wiki",
    "match_map_items", "merge_documents", "merge_with_sidecar",
    "model_tolerance", "open_ends", "parse_document", "parse_point",
    "reconcile_welds", "render_pdf", "save", "save_config",
    "sidecar_path", "split_document", "valve_subtype", "working_dir_for",
    "write_document", "write_sidecar",
]
