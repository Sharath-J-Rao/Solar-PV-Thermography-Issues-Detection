"""Advisory PV field-inspection guidance transcribed from the user PDF.

This module is deliberately presentation-only: it never changes model labels,
class IDs, confidence, review state, training targets, or electrical operation.
"""
from __future__ import annotations

# The source guide's crystalline-silicon triage tiers (PDF page 6). These are
# inspection priorities, not detector confidence or defect severity.
_CRYSTALLINE_PRIORITY = {
    1: frozenset({
        "string_failure", "module_failure", "string_reverse_polarity",
        "tracker_malfunction", "missing_module", "cracked_modules",
    }),
    2: frozenset({
        "diode_failure", "substring_short_circuit", "potential_induced_degradation",
        "module_reverse_polarity", "junction_box_hot", "central_harness_hot",
        "central_busbar_hot", "hotspot", "single_cell_hotspot", "multicell_hotspot",
        "suspected_hotspot", "shade_induced_module_short_circuit",
    }),
    3: frozenset({"dirt", "suspected_soiling", "shadow", "vegetation"}),
}

_CELL_HOT_SUBCATEGORY_INFO = (
    ("Physical damage", "Breakage - Backglass", "Rear-glass crack that may compromise the module seal and permit moisture ingress or corrosion."),
    ("Physical damage", "Breakage - Front Glass", "Visible front-glass crack; inspect module integrity and electrical isolation."),
    ("Physical damage", "P4 Major - cracked", "Severe cell crack across multiple busbars with potentially major power impact."),
    ("Physical damage", "P4 Major", "Major P4 physical/cell defect; confirm the exact manufacturer code in the field."),
    ("Physical damage", "P4 Medium", "Moderate crack or delamination with possible partial power impact."),
    ("Physical damage", "P4 Minor", "Minor crack or scratch; do not infer production impact from the label alone."),
    ("Physical damage", "Damaged Connector", "Damage to junction-box or cable connector that may increase resistance and heating."),
    ("Thin-film / process", "ARC Variation", "Non-uniform anti-reflective coating that may change local optical absorption."),
    ("Thin-film / process", "Film Scratches", "Scratches or abrasion in thin-film/conductive layers; field inspection is required."),
    ("Thin-film / process", "Acid Splash", "Possible chemical residue or etching; confirm visually and with the module supplier."),
    ("Thin-film / process", "Light visible through scribes", "The guide describes this as often cosmetic/non-warrantable; confirm the exact module type and manufacturer warranty before disposition."),
    ("Thin-film / process", "Small Voids - Film Side", "Possible missing material in semiconductor/contact layers."),
    ("Thin-film / process", "Small Voids - Sunny Side", "Possible voids near the light-facing layers."),
    ("Thin-film / process", "SET on Sunny Side", "Possible sputter-etch texture process variation; confirm against supplier criteria."),
    ("External / operational", "Soiling", "Uneven dirt or dust that may reduce irradiance and create local thermal patterns."),
)

# Entries use canonical classes from config/classes.json. A class can be
# documented for one technology and intentionally unavailable for another.
_CRYSTALLINE = {
    "hotspot": ("Localized heating in one or more cells.", "Inspect for soiling, external shade and physical cell/module damage.", 2, "2"),
    "single_cell_hotspot": ("Localized heating in a single cell.", "Inspect the cell, adjacent cells, soiling, shade and physical damage.", 2, "2"),
    "multicell_hotspot": ("Localized heating across multiple cells.", "Inspect for soiling, shade, current mismatch and physical module damage.", 2, "2"),
    "suspected_hotspot": ("A suspected localized hot area; confirm with the source thermal data and visual inspection.", "Treat as provisional until reviewed by a qualified inspector.", 2, "2"),
    "diode_failure": ("One-third, two-thirds or whole-module heating may occur with bypass-diode activity.", "Inspect bypass diodes, cables and electrical connections using qualified procedures.", 2, "2"),
    "module_reverse_polarity": ("A patchwork/checkerboard thermal pattern may be associated with module short-circuit behaviour.", "Confirm with electrical measurements and inspect module connections before remediation.", 2, "2"),
    "substring_short_circuit": ("Irregular heat may be localized to one or more substrings and can resemble PID.", "Check bypass-diode operation and confirm electrically; do not infer the root cause from the pattern alone.", 2, "2-3"),
    "potential_induced_degradation": ("Edge-related heating may be consistent with PID.", "Refer to a qualified PV engineer; review system voltage, grounding design and manufacturer guidance.", 2, "3"),
    "junction_box_hot": ("Compare junction-box temperature with equivalent nearby modules.", "Request qualified PV / level-2 thermography review; high-voltage hazard.", 2, "3"),
    "to_be_investigated": ("An unusual thermal pattern without a confirmed defect category.", "Record observations and request specialist field and electrical investigation.", 2, "3"),
    "module_failure": ("Whole-module heating may be present relative to neighboring modules.", "Check inverter operating state, connectors, cables and fuses.", 1, "3"),
    "string_failure": ("An entire string may be warmer than neighboring strings.", "Inspect combiner connections, cables, fuses, disconnects and widespread shade.", 1, "4"),
    "string_reverse_polarity": ("A string-level short-circuit classification requires electrical confirmation.", "Inspect string wiring and combiner/inverter connections; confirm with qualified electrical tests.", 1, "6"),
    "central_harness_hot": ("A linear hot area may follow the central harness near the tracker drive post.", "Inspect harness routing, connectors, corrosion and contact with the module backsheet; qualified personnel only.", 2, "4"),
    "central_busbar_hot": ("Heating may follow the central busbar, consistent with local resistance/current concentration.", "Arrange electrical testing and qualified module review.", 2, "4"),
    "shade_induced_module_short_circuit": ("Half-cell shading may produce an asymmetric thermal pattern.", "Identify and remove the shading source under site procedures, then verify the module response.", 2, "5"),
    "vegetation": ("Vegetation may shade part of a module or array.", "Verify visually and manage vegetation under site access and electrical-safety procedures.", 3, "5-6"),
    "dirt": ("Dust, bird droppings or debris may reduce local irradiance.", "Verify visually and clean according to site-approved procedures.", 3, "5-6"),
    "suspected_soiling": ("A suspected soiling pattern; inspect the visible module surface before confirmation.", "Confirm visually and compare with site cleaning/soiling records.", 3, "5-6"),
    "shadow": ("A shadow or obstruction may affect module irradiance.", "Identify the obstruction and distinguish temporary shade from persistent site conditions.", 3, "5"),
    "cracked_modules": ("Physical damage may or may not produce a clear thermal signature.", "Inspect glass/cells visually and follow site electrical-safety procedures.", 1, "5"),
    "tracker_malfunction": ("Tracker position may differ from the expected survey/flight reference.", "Compare measured tracker angle with the planned angle; inspect motor/controller logs.", 1, "6"),
    "missing_module": ("A module may be absent from a position shown in the approved plant design.", "Compare against the approved plant layout and verify the physical location before work is raised.", 1, "6"),
}

_THIN_FILM = {
    "string_failure": ("An entire string is elevated in temperature; the guide lists open circuit, disconnected wiring or a blown fuse as possible causes.", "Inspect string wiring, fuses and combiner/inverter disconnects.", "8", "The guide states 100% loss for the affected string; verify with electrical/SCADA data before quantifying."),
    "module_failure": ("More than half of a module may be elevated relative to nearby modules.", "Check open-circuit conditions, wiring, fuse and module damage.", "9", "The guide states 100% loss for the affected module; verify before quantifying."),
    "tracker_malfunction": ("Tracker angle differs from the expected survey angle.", "Inspect tracker motor and controller communication; compare against commanded angle.", "9", "The guide gives a 33-66% tracker impact range; actual impact depends on tracker angle and operating conditions."),
    "cell_failure": ("Localized thin-film cell heating / cell failure, including consolidated full/partial interior & edge cell-hot signatures as well as vegetation, dirt, shadow, suspected hotspot, or cracked module damage.", "Inspect the heated cell area visually for interior/edge cell defects, soiling, vegetation, shading, or glass/film damage and record a field-investigation subcategory.", "10-11", "The guide notes cell-level production impact can range from 0-90% depending on the underlying cause."),
    "full_edge_cell_hot": ("An entire cell is heated at an edge of the module.", "Record a field-investigation subcategory and confirm against the exact thin-film module family.", "10", "The guide notes cell-hot production impact can range from 0-90% depending on the underlying cause."),
    "partial_edge_cell_hot": ("Part of an edge cell is heated.", "Record a field-investigation subcategory and confirm against the exact thin-film module family.", "10", "The guide notes cell-hot production impact can range from 0-90% depending on the underlying cause."),
    "full_interior_cell_hot": ("An entire interior cell is heated.", "Record a field-investigation subcategory and confirm against the exact thin-film module family.", "11", "The guide notes cell-hot production impact can range from 0-90% depending on the underlying cause."),
    "partial_interior_cell_hot": ("Part of an interior cell is heated.", "Record a field-investigation subcategory and confirm against the exact thin-film module family.", "11", "The guide notes cell-hot production impact can range from 0-90% depending on the underlying cause."),
    "centre_brace_hot": ("Heating is observed on the center brace of the module.", "Inspect the central busbar and electrical connections; use qualified personnel.", "12", "The guide describes possible impact of 0-90%; site-specific confirmation is required."),
    "end_brace_hot": ("Heating is observed on the end brace of the module.", "Inspect edge-busbar electrical connections; use qualified personnel.", "12", "The guide describes possible impact of 0-90%; site-specific confirmation is required."),
    "potential_induced_degradation": ("Edge or localized heating on thin-film modules consistent with Suspected Crack Module / PID signature.", "Inspect front/rear glass for P4 or breakage cracks and review string grounding/voltage polarity with a qualified PV engineer.", "10-16", "Production impact depends on crack severity or leakage path (0-90%); confirm visually and electrically on site."),
    "to_be_investigated": ("An unusual thermal pattern does not match the listed defect patterns.", "Record observations and investigate on site; do not force a root-cause label.", "13", "The guide describes possible impact of 0-100%; do not use this as an automatic production-loss estimate."),
    "vegetation": ("Vegetation or its shadow heats/shades part of a module.", "Verify visually and manage vegetation under site safety procedures.", "13", "The guide relates impact to shaded area; actual generation impact requires site data."),
}


def _subcategory_payload() -> list[dict[str, str]]:
    return [
        {"category": category, "name": name, "definition": definition}
        for category, name, definition in _CELL_HOT_SUBCATEGORY_INFO
    ]


def get_defect_guidance(module_type: str, class_name: str) -> dict | None:
    """Return technology-specific advisory guidance for a canonical detector class.

    Guidance is informational only. It never changes detector labels, confidence,
    review state, training targets, or assigns severity.
    """
    from .module_types import normalize_module_type

    try:
        module = normalize_module_type(module_type)
    except ValueError:
        return None
    name = str(class_name or "").strip().casefold()
    entries = (
        _CRYSTALLINE if module == "crystalline_silicon"
        else _THIN_FILM if module == "thin_film" else {}
    )
    entry = entries.get(name)
    if entry is None:
        return None

    if module == "crystalline_silicon":
        pattern, action, priority, pages = entry
        impact = None
        high_voltage = name in {
            "junction_box_hot", "potential_induced_degradation",
            "substring_short_circuit", "module_reverse_polarity",
            "string_reverse_polarity",
        }
        subcategories = []
        subcategory_info = []
    else:
        pattern, action, pages, impact = entry
        priority = None
        high_voltage = name in {
            "string_failure", "module_failure", "tracker_malfunction",
            "centre_brace_hot", "end_brace_hot", "potential_induced_degradation",
        }
        subcategory_info = _subcategory_payload() if name in {
            "cell_failure", "full_edge_cell_hot", "partial_edge_cell_hot", "full_interior_cell_hot",
            "partial_interior_cell_hot", "to_be_investigated",
        } else []
        subcategories = [item["name"] for item in subcategory_info]

    return {
        "available": True,
        "module_type": module,
        "class_name": name,
        "thermal_pattern": pattern,
        "recommended_check": action,
        "reference_priority": priority,
        "priority_is_advisory": True,
        "reference_impact_note": impact,
        "impact_is_site_specific": True,
        "high_voltage_caution": (
            "Potential electrical hazard: inspection and electrical work must be performed only by appropriately qualified personnel under site procedures."
            if high_voltage else None
        ),
        "cell_hot_subcategories": subcategories,
        "cell_hot_subcategory_guidance": subcategory_info,
        "source_pages": pages,
        "source": "User-provided defects-and-remediations.pdf; advisory field reference only.",
        "source_disclaimer": "The PDF states that its information is based on explanations provided by another client. Confirm against the current module manufacturer's documentation and site procedures.",
        "diagnosis_warning": "This guidance does not establish root cause, quantify generation loss, change detector classes, or replace qualified field/electrical inspection.",
    }
