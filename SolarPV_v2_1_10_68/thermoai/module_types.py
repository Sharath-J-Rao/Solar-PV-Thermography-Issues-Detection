"""Canonical PV module technology labels and technology-specific QC applicability."""
from __future__ import annotations

import re


MODULE_TYPE_LABELS = {
    "crystalline_silicon": "Poly / crystalline silicon",
    "thin_film": "Thin-film",
    "mixed": "Mixed module technologies",
    "other": "Other / unknown",
}

# These classes are not applicable to the stated technology according to the
# inspection rules supplied for this application. They remain in the global
# taxonomy; the per-site masks prevent them being trained as ordinary negatives
# for unrelated, partially labelled technology folders.
MODULE_TYPE_EXCLUDED_CLASS_NAMES = {
    "thin_film": frozenset({
        "hotspot",
        "diode_failure",
        "suspected_soiling",
        "shade_induced_module_short_circuit",
        "substring_short_circuit",
        "single_cell_hotspot",
        "multicell_hotspot",
        "junction_box_hot",
    }),
    "crystalline_silicon": frozenset({
        "cell_failure",
        "full_interior_cell_hot",
        "partial_interior_cell_hot",
        "full_edge_cell_hot",
        "partial_edge_cell_hot",
    }),
    "mixed": frozenset(),
    "other": frozenset(),
}

# Dataset folders use stable, human-readable names, not the internal API key.
DATASET_MODULE_FOLDERS = {
    "crystalline_silicon": "poly",
    "thin_film": "thin_film",
    "other": "other",
}


def normalize_module_type(value: str | None, *, allow_mixed: bool = True) -> str:
    """Normalize known user aliases to the application's canonical module type."""
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().casefold()).strip("_")
    aliases = {
        "poly": "crystalline_silicon",
        "polycrystalline": "crystalline_silicon",
        "mono": "crystalline_silicon",
        "mono_poly": "crystalline_silicon",
        "crystalline": "crystalline_silicon",
        "crystalline_silicon": "crystalline_silicon",
        "thinfilm": "thin_film",
        "thin_film": "thin_film",
        "amorphous": "thin_film",
        "mixed": "mixed",
        "mixed_site": "mixed",
        "other": "other",
        "unknown": "other",
    }
    normalized = aliases.get(text)
    allowed = {"crystalline_silicon", "thin_film", "other"}
    if allow_mixed:
        allowed.add("mixed")
    if normalized not in allowed:
        options = ", ".join(sorted(allowed))
        raise ValueError(f"Unsupported PV module technology {value!r}; choose one of: {options}.")
    return normalized


def module_type_folder_name(value: str | None) -> str:
    """Return the separate Training Data\\Datasets subfolder for a technology."""
    module_type = normalize_module_type(value, allow_mixed=False)
    return DATASET_MODULE_FOLDERS[module_type]


def module_type_warning(value: str | None) -> str | None:
    """Return the explicit mixed-site interpretation warning, when applicable."""
    module_type = normalize_module_type(value)
    if module_type == "mixed":
        return (
            "Mixed site selected: the site contains more than one PV module technology; "
            "detections may vary by module technology. Review all findings against the "
            "physical module type and site context."
        )
    return None
