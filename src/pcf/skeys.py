"""SKEY interpretation and joint-type inference.

SKEYs (Isogen symbol keys) usually encode the end connection in their final
two characters. Joint inference follows the proven wmdb heuristics:
weld-neck implies butt weld, slip-on implies fillet weld, and a weld record
with no usable SKEY inherits the previous component's SKEY.
"""

from __future__ import annotations

import re

# End-connection suffix -> joint type.
_SUFFIX_JOINTS = {
    "BW": "BW",   # butt weld
    "SW": "SW",   # socket weld
    "SC": "THD",  # screwed / threaded
    "FL": "FLG",  # flanged
    "PL": "PL",   # plain end
    "CP": "CP",   # compression
    "WN": "BW",   # weld neck flange -> butt weld
    "SO": "FW",   # slip-on flange -> fillet weld
}

WELD_JOINT_TYPES = {"BW", "SW", "FW"}


def joint_from_skey(skey: str | None) -> str | None:
    """Joint type implied by a SKEY's trailing two characters."""
    if not skey or len(skey) < 2:
        return None
    return _SUFFIX_JOINTS.get(skey[-2:].upper())


def connection_from_skey(skey: str | None) -> str | None:
    """End-connection code (BW/SW/SC/FL/PL/CP/PF/CL/GL/FA) implied by a SKEY."""
    if not skey or len(skey) < 2:
        return None
    key = skey.strip().upper()
    suffix = key[-2:]
    if suffix in ("BW", "SW", "SC", "FL", "PL", "CP", "PF", "CL", "GL", "FA"):
        return suffix
    if suffix == "WN":
        return "BW"
    if suffix == "SO":
        # Slip-on flanges (FLSO, FOSO, JFSO) imply a flanged mating face;
        # set-on / stub-in tees (TESO, TSSO, TTSO, TOSO, TYSO) are welded.
        if len(key) >= 4 and key[:2] in ("FL", "FO", "JF"):
            return "FL"
        return None
    return None


_PULLED_BEND_SKEYS = {"PB", "PB+D"}


def is_pulled_bend(component_type: str, skey: str | None) -> bool:
    """True for a PCF pulled/pipe bend (BEND with SKEY PB or PB+D).

    Per PCF Reference Guide V15 §20 (Pulled Bends), a pulled bend is formed
    from pipe: it has no welds, does not appear as a separate fitting in the
    BOM, and its arc length is added to pipe length. Welded/fitting bends
    (PBBW, BE**, MI**, L@**) and ELBOW records are NOT pulled bends.
    """
    return (
        component_type.strip().upper().replace("_", "-") == "BEND"
        and (skey or "").strip().upper() in _PULLED_BEND_SKEYS
    )


# Component type -> short display class used by the renderer and reports.
def classify(component_type: str) -> str:
    t = component_type.upper().replace("_", "-")
    if t.startswith("PIPE") or t == "NIPPLE":
        return "PIPE"
    if t.startswith("ELBOW") or t.startswith("BEND"):
        return "ELBOW"
    if t.startswith(("TEE-SET-ON", "TEE-STUB", "OLET", "ELBOLET", "CROSS-SET-ON", "CROSS-STUB")):
        return "OLET"
    # Branch bosses come out of real exporters under their trade names --
    # WELDOLET, SOCKOLET, THREDOLET, NIPOLET, LATROLET -- none of which
    # *start* with "OLET", so they used to fall through to OTHER and draw as
    # a bare line. Hyphens and underscores are already normalised above, and
    # stripping them catches THREAD-O-LET too.
    if "OLET" in t.replace("-", ""):
        return "OLET"
    if t.startswith("TEE") or t.startswith("CROSS") or t.startswith("Y-PIECE"):
        return "TEE"
    if t.startswith("VALVE"):
        return "VALVE"
    if t.startswith("FLANGE") or t.startswith("LAPJOINT") or t.startswith("LAP-JOINT"):
        return "FLANGE"
    if t.startswith("REDUCER"):
        return "REDUCER"
    if t == "SAFETY-DISC":
        return "SAFETY_DISC"
    if t == "GASKET" or t.startswith("MISC-HYGIENIC"):
        return "GASKET"
    if t == "WELD":
        return "WELD"
    if t in ("BOLT", "NUT"):
        return "BOLT"
    if t in ("SUPPORT", "REINFORCEMENT-PAD", "PENETRATION-PLATE"):
        return "SUPPORT"
    if t.startswith("INSTRUMENT") or t.startswith("MISC-COMPONENT"):
        return "INSTRUMENT"
    if t.startswith("FILTER") or t.startswith("TRAP"):
        return "FILTER"
    if t == "CAP":
        return "CAP"
    if t in ("COUPLING", "UNION", "CONNECTOR", "CLAMP"):
        return "COUPLING"
    if t == "GAP":
        return "GAP"
    if t == "MULTI-PORT-COMPONENT":
        return "MULTIPORT"
    if t == "FLOW-ARROW":
        return "FLOW_ARROW"
    if t.startswith(("END-CONNECTION", "END-POSITION", "TAP-CONNECTION")):
        return "CONNECTION"
    if t.startswith("MESSAGE"):
        return "MESSAGE"
    return "OTHER"


# Catalog families. See references/render_spec.md for source links and the
# boundary between a known component family and a project-specific symbol.
_VALVE_FAMILIES = {
    "AV": "ANGLE", "AR": "RELIEF", "AX": "PRESSURE_REDUCING",
    "VB": "BALL", "VC": "CHECK", "CK": "CHECK", "NV": "CHECK",
    "VD": "DIAPHRAGM", "VG": "GLOBE", "VK": "COCK", "KV": "COCK",
    "VN": "NEEDLE", "VP": "PLUG", "VR": "RELIEF", "VS": "SLIDE",
    "VT": "GATE", "VX": "PRESSURE_REDUCING", "VY": "BUTTERFLY",
    "V3": "MULTIWAY", "V4": "MULTIWAY",
}
_CONTROL_INDICATORS = {
    **dict.fromkeys(("CV", "CA", "C3", "C4"), "CONTROL"),
    **dict.fromkeys(("SV", "SA", "S3", "S4"), "SQUARE"),
    **dict.fromkeys(("MV", "MA", "M3", "M4"), "MOTOR"),
    **dict.fromkeys(("HV", "HA", "H3", "H4"), "HAND"),
}
_INSTRUMENT_VALVES = {"RA": "RELIEF", "RV": "RELIEF", "XA": "PRESSURE_REDUCING"}


_CATALOG_ENDS = {"BW", "CP", "SW", "FL", "SC", "PL", "LN", "LC", "LR",
                 "MP", "PF", "GL", "CL", "FA", "BS", "SB", "GF"}


def _skey_family(skey: str | None) -> str:
    key = (skey or "").strip().upper()
    # SKEYs are 2-4 characters. Avoid accidentally assigning a custom
    # exporter word (e.g. VG_CUSTOM) from its first two characters.
    return (key[:2] if len(key) == 2 or
            (len(key) == 4 and key[2:] in _CATALOG_ENDS) else "")


def control_indicator(skey: str | None) -> str | None:
    """Catalog indicator families; unrelated instrument keys do not match."""
    return _CONTROL_INDICATORS.get(_skey_family(skey))


def is_instrument_valve(skey: str | None) -> bool:
    """Known control or regulator symbol carried as an INSTRUMENT record."""
    return control_indicator(skey) is not None or _skey_family(skey) in _INSTRUMENT_VALVES


_VALVE_DESCRIPTION_RULES = (
    (r"check|non[- ]return|nrv", "CHECK"),  # includes ball check, not ball valve
    (r"pressure[- ]reducing|pressure[- ]reduc(?:er|tion)", "PRESSURE_REDUCING"),
    (r"relief|safety[- ]valve|psv", "RELIEF"),
    (r"butterfly|bfly", "BUTTERFLY"), (r"ball", "BALL"), (r"globe", "GLOBE"),
    (r"needle", "NEEDLE"), (r"plug", "PLUG"), (r"pinch", "PINCH"),
    (r"diaphragm", "DIAPHRAGM"), (r"gate", "GATE"), (r"cock", "COCK"),
    (r"slide", "SLIDE"),
)


def valve_subtype(description: str | None, skey: str | None) -> str:
    """Specific catalog family first, then words for generic/custom exports."""
    family = _skey_family(skey)
    if family in _CONTROL_INDICATORS:
        return "CONTROL"
    if family in _VALVE_FAMILIES:
        return _VALVE_FAMILIES[family]
    if family in _INSTRUMENT_VALVES:
        return _INSTRUMENT_VALVES[family]
    for pattern, subtype in _VALVE_DESCRIPTION_RULES:
        if re.search(rf"\b(?:{pattern})\b", description or "", re.IGNORECASE):
            return subtype
    return "BASIC"


def valve_operator(description: str | None, skey: str | None) -> str | None:
    """Display explicit operator evidence; don't infer a specific actuator."""
    indicator = control_indicator(skey)
    if indicator and indicator != "CONTROL":
        return indicator
    for pattern, operator in (
            (r"motor(?:ized|ised|[- ]operated)|electric[- ]actuat(?:ed|or)", "MOTOR"),
            (r"hand[- ]?wheel|manual[- ]wheel", "HAND"),
            (r"lever[- ]operated|lever[- ]handle", "LEVER"),
            (r"pneumatic(?:ally)?[- ]actuat(?:ed|or)|air[- ]actuated", "PNEUMATIC")):
        if re.search(rf"\b(?:{pattern})\b", description or "", re.IGNORECASE):
            return operator
    return indicator


_TRAP_GEOMETRIES = {"TI": "INLINE", "TA": "ANGLE", "TO": "OFFSET", "TR": "RETURN"}
_FILTER_GEOMETRIES = {
    "FI": "INLINE", "FA": "ANGLE", "FO": "OFFSET", "FR": "RETURN", "FX": "RETURN",
    "FY": "Y",
}


def filter_symbol(component_type: str, description: str | None,
                  skey: str | None) -> tuple[str, str]:
    """Schematic device family and flow-path shape for FILTER/TRAP records."""
    family = _skey_family(skey)
    t = component_type.upper().replace("_", "-")
    if family in _TRAP_GEOMETRIES:
        return "TRAP", _TRAP_GEOMETRIES[family]
    geometry = _FILTER_GEOMETRIES.get(family)
    if geometry is None:
        geometry = next((v for v in ("ANGLE", "OFFSET", "RETURN") if v in t), "INLINE")
    if t.startswith("TRAP") and family not in _FILTER_GEOMETRIES:
        return "TRAP", geometry
    y_strainer = re.search(r"\by[ -]?(?:type[ -]+)?(?:filter|strainer)\b",
                           description or "", re.IGNORECASE)
    if geometry == "Y" or (geometry == "INLINE" and y_strainer):
        return "FILTER", "Y"
    return "FILTER", geometry


def is_blind_flange(component_type: str, description: str | None = None,
                    skey: str | None = None) -> bool:
    return ((skey or "").strip().upper() == "FLBL" or "BLIND" in component_type.upper()
            or bool(re.search(r"\bblind\b", description or "", re.IGNORECASE)))


def is_slip_on_flange(description: str | None) -> bool:
    if not description:
        return False
    hay = description.lower()
    return "slip-on" in hay or "slip on" in hay or "(slip-on)" in hay or " so " in f" {hay} "


# Real exports are inconsistent about flanges: plenty of them arrive as
# COUPLING/OTHER records whose only evidence of being a flange is the
# description ("Sch.80 Weld Neck Flange RF #300") or a FL- SKEY. Symbol
# dispatch and dimension landmarks need to see those as flanges; the BOM,
# cut list, and weld derivation keep using classify() unchanged so material
# accounting is never altered by a display heuristic.
_FLANGE_WORDS = ("flange", "flg", "blind")


def looks_like_flange(component_type: str, description: str | None = None,
                      skey: str | None = None) -> bool:
    """Display-level flange test: the class, the SKEY, or the description."""
    if classify(component_type) == "FLANGE":
        return True
    if classify(component_type) not in ("COUPLING", "OTHER"):
        return False
    if skey and skey.upper().startswith("FL"):
        return True
    hay = (description or "").lower()
    return any(word in hay for word in _FLANGE_WORDS)


def is_weld_coupling(component_type: str, description: str | None = None,
                     skey: str | None = None) -> bool:
    """A COUPLING record that is really a weld, not a piece of material.

    The tell is "weld" in the description ("Shop Weld - .0625"), but that
    word also opens "Weld Neck Flange RF STD #150" -- and the dominant
    exporter dialect ships weld-neck flanges as COUPLING records. Matching
    on the word alone dropped those flanges off the BOM and off the sheet's
    callouts while they were still drawn, so a flange test comes first: a
    flange is material and is always accounted for.
    """
    if classify(component_type) != "COUPLING":
        return False
    if looks_like_flange(component_type, description, skey):
        return False
    # "Socket Weld Coupling" and "Butt Weld Union" are real material.
    # Reserve this heuristic for the exporter's joint-only descriptions;
    # the caller separately checks its modelled gap length.
    if re.search(r"\b(?:coupling|union|connector|clamp|adapter|nipple|fitting)\b",
                 description or "", re.IGNORECASE):
        return False
    return bool(re.match(
        r"^\s*(?:(?:shop|field(?:[- ]fit)?|site|offshore|socket|butt|fillet)[ -]+)*weld\b",
        description or "", re.IGNORECASE))


# Annotation records an exporter ships as components: pipe flow arrows and
# slope arrows. They are drafting marks, not things anyone buys or welds.
_ANNOTATION_WORDS = ("flow arrow", "slope arrow")


def is_annotation_symbol(component_type: str, description: str | None = None,
                         skey: str | None = None) -> bool:
    """A record that is a drawing symbol rather than a piece of material.

    Exporters emit pipe flow arrows and slope arrows as MISC-COMPONENT
    records carrying a single repeated point and zero weight. They classify
    as INSTRUMENT, so they used to earn a BOM row, an item number and a
    balloon apiece -- a fabricator was being asked to buy a slope arrow --
    while drawing nothing, because a symbol whose two ends are the same
    point has no axis to draw a body along.

    Matched on the description, which is unambiguous ("6 inch pipe slope
    arrow"): no real material is named a flow or slope arrow. The SKEY these
    arrive under (CHPL) is not specific enough to key on by itself. Pass the
    *resolved* description -- the component's own, falling back to the
    MATERIALS table -- because plenty of exports name the part in only one
    of the two.
    """
    hay = (description or "").lower()
    return any(word in hay for word in _ANNOTATION_WORDS)
