"""pcf - parse, edit, split, merge, and render Piping Component Files.

Flat public API; scripts and agents should import from here.
"""

from .continuations import Continuation, build_continuation_map
from .cutlist import BranchInfo, CutPiece, EndInfo, build_cutlist, pulled_bend_arc_length
from .dims import (
    Dimension,
    infer_dimensions,
    load_sidecar,
    merge_with_sidecar,
    sidecar_path,
    write_sidecar,
)
from .flow import FlowArrow, derive_flow_arrows
from .jacket import (
    jacket_olet_dimensions,
    jacket_sections,
    load_jacket_document,
)
from .geometry import (
    ConnectivityGraph,
    bounding_box,
    flood_values,
    model_tolerance,
    open_ends,
)
from .model import AttrLine, Component, PcfDocument, Pipeline, Point, parse_point
from .options import (
    DEFAULT_TARGET,
    OPTION_NUMBERS,
    aggregate_candidates,
    best_split_key,
    build_split_options,
    cohesive_keys,
    combine_file_options,
    count_field_welds,
    distance_drawing_count,
    options_are_trivial,
    recommend_option,
    survey_report,
)
from .parser import load, parse_document, save, write_document
from .project import (
    ARCHIVE_SUFFIXES,
    DEFAULT_WORKSPACE_NAME,
    DRAWINGS_DIR,
    SOURCE_DIR,
    WORKING_DIR,
    ZIP_RULE,
    ProjectConfig,
    archive_file,
    drawings_dir_for,
    find_project_root,
    find_stray_archives,
    init_project,
    is_archive,
    is_sheet_pcf,
    load_config,
    log_to_wiki,
    resolve_src_dir,
    sanitize_sheet_value,
    save_config,
    sheet_parent_stem,
    stray_archive_problem,
    working_dir_for,
)
from .render import (
    DISTRACTOR_KINDS,
    OPT_IN_DISTRACTOR_KINDS,
    BomLine,
    Callout,
    DistractorPoint,
    FlangeTieIn,
    RenderOptions,
    RenderResult,
    WeldPosition,
    build_distractors_payload,
    build_welds_payload,
    render_pdf,
    write_distractors_json,
    write_welds_json,
)
from .themes import (
    BOLTED_SUPPORT_STYLES,
    TIEIN_FLANGE_STYLES,
    WELDED_SUPPORT_STYLES,
)
from .skeys import classify, connection_from_skey, is_pulled_bend, joint_from_skey, valve_subtype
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
    KeySurvey,
    MergeError,
    MergeResult,
    SplitError,
    SplitResult,
    default_split_distance,
    merge_documents,
    split_by_distance,
    split_by_key,
    split_document,
    survey_split_keys,
)
from .units import (
    bore_to_inch,
    bore_to_nps,
    coord_to_inch_factor,
    coord_to_mm_factor,
    format_feet_inches,
    format_nps,
)
from .welds import Weld, component_spools, derive_welds
from .zipmap import (
    DEFAULT_ZIPMAP_DPI,
    DEFAULT_ZIPMAP_SCHEMA_ID,
    ITEM_DB_KEYS,
    PRIVILEGED_ITEM_KEYS,
    ZIPMAP_VERSION,
    build_zipmap_document,
    extract_label_map,
    parse_field_map,
    rasterize_pdf_to_png,
    reconcile_zipmap,
    weld_bim_component_id,
    write_zipmap,
)

__version__ = "0.3.1"

__all__ = [
    "ARCHIVE_SUFFIXES",
    "DEFAULT_RECONCILE_TOLERANCE", "DEFAULT_TARGET", "DEFAULT_WORKSPACE_NAME",
    "DEFAULT_ZIPMAP_DPI", "DEFAULT_ZIPMAP_SCHEMA_ID",
    "DRAWINGS_DIR", "DISTRACTOR_KINDS", "ITEM_DB_KEYS", "MAP_ITEM_ID_COLUMN", "OPTION_NUMBERS",
    "OPT_IN_DISTRACTOR_KINDS", "PRIVILEGED_ITEM_KEYS",
    "BOLTED_SUPPORT_STYLES", "SOURCE_DIR", "TIEIN_FLANGE_STYLES", "WELDED_SUPPORT_STYLES", "WORKING_DIR", "ZIPMAP_VERSION", "ZIP_RULE",
    "AddedWeld", "AttrLine", "BomLine", "BranchInfo", "Callout",
    "CarriedWeld", "Component", "ConnectivityGraph", "Continuation", "CutPiece",
    "Dimension", "DistractorPoint", "EndInfo", "FlangeTieIn", "FlowArrow", "KeySurvey", "MapItem", "MergeError", "MergeResult",
    "PcfDocument", "Pipeline", "Point", "ProjectConfig", "RecordMatch",
    "RecordResult", "ReconcileResult", "RemovedWeld", "RenderOptions",
    "RenderResult", "SplitError", "SplitResult", "Weld", "WeldPosition",
    "aggregate_candidates", "archive_file", "best_split_key",
    "bore_to_inch", "bore_to_nps", "bounding_box",
    "build_continuation_map",
    "build_cutlist", "build_distractors_payload", "build_split_options", "build_welds_payload", "build_zipmap_document", "classify", "cohesive_keys",
    "combine_file_options", "component_spools", "connection_from_skey",
    "count_field_welds",
    "coord_to_inch_factor", "coord_to_mm_factor",
    "default_split_distance", "derive_flow_arrows", "derive_welds", "distance_drawing_count",
    "drawings_dir_for", "extract_label_map", "find_project_root", "find_stray_archives",
    "flood_values",
    "format_feet_inches",
    "format_nps", "infer_dimensions", "init_project", "is_archive",
    "is_sheet_pcf",
    "is_pulled_bend",
    "jacket_olet_dimensions", "jacket_sections",
    "joint_from_skey",
    "load", "load_config", "load_jacket_document", "load_sidecar", "log_to_wiki",
    "match_map_items", "merge_documents", "merge_with_sidecar",
    "model_tolerance", "open_ends", "options_are_trivial",
    "parse_document", "parse_field_map", "parse_point", "pulled_bend_arc_length",
    "rasterize_pdf_to_png",
    "recommend_option", "reconcile_welds", "reconcile_zipmap", "render_pdf", "resolve_src_dir",
    "sanitize_sheet_value", "save",
    "save_config", "sheet_parent_stem", "sidecar_path",
    "split_by_distance", "split_by_key", "split_document",
    "stray_archive_problem",
    "survey_report", "survey_split_keys", "valve_subtype",
    "weld_bim_component_id",
    "working_dir_for", "write_distractors_json", "write_document", "write_sidecar", "write_welds_json", "write_zipmap",
]
