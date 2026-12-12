"""Advisory field-inspection guidance transcribed from the user-provided PV defect PDF."""
from __future__ import annotations

from copy import deepcopy


_CELL_HOT_SUBCATEGORIES = (
    "ARC Variation", "Damaged Connector", "Breakage - Backglass",
    "Breakage - Front Glass", "Film Scratches", "Acid Splash", "P4 Minor",
    "P4 Medium", "P4 Major", "P4 Major - cracked", "Small voids on Film side",
    "Small voids on Sunny Side", "Light visible through scribes",
    "SET on Sunny Side", "Soiling",
)

# This registry is reviewer guidance only. It is deliberately separate from the
# canonical detector taxonomy so it can never alter model indices or labels.
_DEFECTS = {
    "crystalline_silicon": {
        "hotspot": ("Localized cell heating.", "Check soiling, external shade and physical cell/module damage.", None),
        "diode_failure": ("One-third, two-thirds or whole-module heating may occur.", "Check bypass diodes, cables and electrical connections.", None),
        "module_reverse_polarity": ("Patchwork or checkerboard heating may be present.", "Confirm with electrical measurements; inspect module connections.", None),
        "substring_short_circuit": ("Irregular heat may be localized to a substring and can resemble PID.", "Inspect bypass-diode operation and confirm electrically.", None),
        "potential_induced_degradation": ("Edge-related heating may be consistent with PID.", "Confirm with appropriate electrical tests; do not diagnose from pattern alone.", None),
        "junction_box_hot": ("Compare junction-box temperature with nearby modules.", "Request qualified PV / level-2 thermography review.", None),
        "to_be_investigated": ("Unusual pattern without a confirmed category.", "Record observations and request specialist field/electrical investigation.", None),
        "module_failure": ("Whole-module heating may be present.", "Check connectors, cables, fuses and operating state.", None),
        "string_failure": ("An entire string may be warmer than neighboring strings.", "Inspect combiner connections, cables, fuses and disconnects.", None),
        "central_harness_hot": ("A linear hot area may follow the central harness.", "Inspect harness routing, connectors and contact with the module backsheet.", None),
        "central_busbar_hot": ("Heating may follow the central busbar.", "Arrange electrical testing and qualified module review.", None),
        "shade_induced_module_short_circuit": ("Half-cell shading may create an asymmetric thermal pattern.", "Identify and remove the shading source; verify the module response.", None),
        "vegetation": ("Vegetation may shade part of the module or array.", "Verify visually and clear vegetation under site safety procedures.", None),
        "dirt": ("Dust, bird droppings or debris may reduce local irradiance.", "Verify visually and clean according to site procedures.", None),
        "cracked_modules": ("Physical damage may or may not produce a clear thermal signature.", "Inspect glass/cells visually and follow site electrical safety procedures.", None),
        "tracker_malfunction": ("Tracker angle may differ from the expected survey position.", "Compare tracker position with the flight reference; inspect motor/controller.", None),
        "missing_module": ("A module may be absent from its expected array position.", "Compare with the approved plant layout and inspect the location.", None),
    },
    "thin_film": {
        "string_failure": ("String-wide elevated temperature; reference severity 2.", "Check for open circuit, disconnected wiring, blown fuse or combiner/inverter disconnect.", 2),
        "module_failure": ("Module-wide elevated temperature; reference severity 2.", "Check for open circuit, wiring, fuse or module damage.", 2),
        "tracker_malfunction": ("Unexpected tracker angle; reference severity 2.", "Compare with the planned flight angle and inspect motor/controller communication.", 2),
        "full_edge_cell_hot": ("An entire cell is heated at a module edge; reference severity 2.", "Inspect the cell and record a field-investigation subcategory.", 2),
        "partial_edge_cell_hot": ("Part of an edge cell is heated; reference severity 2.", "Inspect the cell and record a field-investigation subcategory.", 2),
        "full_interior_cell_hot": ("An entire interior cell is heated; reference severity 2.", "Inspect the cell and record a field-investigation subcategory.", 2),
        "partial_interior_cell_hot": ("Part of an interior cell is heated; reference severity 2.", "Inspect the cell and record a field-investigation subcategory.", 2),
        "centre_brace_hot": ("Center-brace heating; reference severity 2.", "Inspect central busbar/electrical connections.", 2),
        "end_brace_hot": ("End-brace heating; reference severity 2.", "Inspect edge busbar/electrical connections.", 2),
        "to_be_investigated": ("Unusual thermal pattern; reference severity 2.", "Record observations and investigate the root cause in the field.", 2),
        "vegetation": ("Vegetation/shadow heating; reference severity 1.", "Verify visually and clear vegetation under site safety procedures.", 1),
    },
}


def get_defect_guidance(module_type: str, class_name: str) -> dict | None:
    """Return a defensive copy of advisory guidance for a canonical detector class."""
    module = str(module_type or "").strip().casefold()
    name = str(class_name or "").strip().casefold()
    entry = _DEFECTS.get(module, {}).get(name)
    if entry is None:
        return None
    pattern, action, severity = entry
    return {
        "available": True,
        "module_type": module,
        "class_name": name,
        "thermal_pattern": pattern,
        "recommended_check": action,
        "reference_severity": severity,
        "severity_is_advisory": True,
        "cell_hot_subcategories": list(_CELL_HOT_SUBCATEGORIES)
        if module == "thin_film" and name in {
            "full_edge_cell_hot", "partial_edge_cell_hot",
            "full_interior_cell_hot", "partial_interior_cell_hot",
        } else [],
        "temperature_delta_note": (
            "The reference guide notes severity level 3 when a thin-film defect delta is >40 °C. "
            "Apply only to a confirmed radiometric Celsius measurement; never infer it from palette colours or raw digital numbers."
            if module == "thin_film" else None
        ),
        "source_pages": "1-6" if module == "crystalline_silicon" else "7-17",
        "source": "User-provided defects-and-remediations.pdf; advisory field reference only.",
    }
