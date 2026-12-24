"""Canonical PV module technology labels and technology-specific QC applicability."""
from __future__ import annotations

import re
from typing import Any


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

# Technology-specific class consolidation rules (enabled by default in Make Dataset and Detection):
# - Poly / crystalline_silicon -> 'hotspot' (index 1), mapping vegetation, dirt, shadow, cracked_modules,
#   potential_induced_degradation ('Suspected Crack Module' / visual crack on Poly), suspected_soiling,
#   single_cell_hotspot, multicell_hotspot, suspected_hotspot, shade_induced_module_short_circuit,
#   and junction_box_hot to 'hotspot' (with zero cell_failure / cell-hot classes in Poly).
# - Thin-film -> 'cell_failure' (index 21, 'Cell Failure'), mapping vegetation, dirt, shadow,
#   cracked_modules, suspected_hotspot, full_interior_cell_hot, partial_interior_cell_hot,
#   full_edge_cell_hot, and partial_edge_cell_hot to 'cell_failure'.
# - Suspected Crack Module / PID ('potential_induced_degradation', index 7) is a standalone active class
#   ONLY in Thin-film (and Mixed/Other), while consolidating to 'hotspot' in Poly / crystalline_silicon.
# - Coldspot ('coldspot', index 27) remains separate in both technologies.
POLY_CONSOLIDATED_TARGET_CLASS = "hotspot"
POLY_CONSOLIDATED_SOURCE_CLASSES: frozenset[str] = frozenset({
    "suspected_soiling",
    "dirt",
    "vegetation",
    "single_cell_hotspot",
    "multicell_hotspot",
    "shadow",
    "suspected_hotspot",
    "cracked_modules",
    "potential_induced_degradation",
    "shade_induced_module_short_circuit",
    "junction_box_hot",
})

THIN_FILM_CONSOLIDATED_TARGET_CLASS = "cell_failure"
THIN_FILM_CONSOLIDATED_SOURCE_CLASSES: frozenset[str] = frozenset({
    "vegetation",
    "dirt",
    "shadow",
    "cracked_modules",
    "suspected_hotspot",
    "full_interior_cell_hot",
    "partial_interior_cell_hot",
    "full_edge_cell_hot",
    "partial_edge_cell_hot",
})


# Classes that are never a primary Stage-1 target in EITHER Poly or Thin-Film (remapped or excluded in both).
# Excludes 'potential_induced_degradation' so Thin-Film and combined 'all' runs keep Suspected Crack Module active.
ALL_STAGE1_REMAPPED_SOURCE_CLASSES: frozenset[str] = (
    (POLY_CONSOLIDATED_SOURCE_CLASSES | MODULE_TYPE_EXCLUDED_CLASS_NAMES["crystalline_silicon"])
    & (THIN_FILM_CONSOLIDATED_SOURCE_CLASSES | MODULE_TYPE_EXCLUDED_CLASS_NAMES["thin_film"])
) - {POLY_CONSOLIDATED_TARGET_CLASS, THIN_FILM_CONSOLIDATED_TARGET_CLASS}
POLY_ONLY_REMAPPED_SOURCE_CLASSES: frozenset[str] = POLY_CONSOLIDATED_SOURCE_CLASSES - THIN_FILM_CONSOLIDATED_SOURCE_CLASSES
THIN_FILM_ONLY_REMAPPED_SOURCE_CLASSES: frozenset[str] = THIN_FILM_CONSOLIDATED_SOURCE_CLASSES - POLY_CONSOLIDATED_SOURCE_CLASSES


def resolve_technology_class_consolidation(value: str | None) -> tuple[str | None, frozenset[str]]:
    """Return ``(target_canonical_class_name, source_class_names_frozenset)`` for a module technology."""
    normalized = normalize_module_type(value, allow_mixed=True)
    if normalized == "thin_film":
        return THIN_FILM_CONSOLIDATED_TARGET_CLASS, THIN_FILM_CONSOLIDATED_SOURCE_CLASSES
    if normalized == "crystalline_silicon":
        return POLY_CONSOLIDATED_TARGET_CLASS, POLY_CONSOLIDATED_SOURCE_CLASSES
    return None, frozenset()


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


def consolidate_class_index_for_technology(
    class_index: int,
    module_type: str | None,
    *,
    consolidate: bool = True,
    class_map: Any = None,
) -> int:
    """Map technology-consolidated visual/sub-cell class index (including suspected_soiling on Poly) to its canonical thermal target."""
    idx = int(class_index)
    if not consolidate or not module_type or not str(module_type).strip():
        return idx
    try:
        norm_mod = normalize_module_type(module_type, allow_mixed=True)
    except ValueError:
        return idx
    if norm_mod not in {"crystalline_silicon", "thin_film"}:
        return idx
    target_name, source_names = resolve_technology_class_consolidation(norm_mod)
    if not target_name or not source_names:
        return idx
    if class_map is None:
        from .config import load_class_map
        class_map = load_class_map()
    cur_entry = class_map.model_by_index.get(idx)
    if not cur_entry:
        return idx
    if str(cur_entry.get("name") or "") in source_names:
        target_idx = class_map.model_index_by_name.get(target_name)
        if target_idx is not None:
            return int(target_idx)
    return idx


def consolidate_focus_class_indices(
    focus_classes: list[int] | None,
    module_type: str | None,
    *,
    consolidate: bool = True,
) -> list[int] | None:
    """Collapse any remapped focus_classes into their single canonical thermal target for Sequential Training."""
    if not focus_classes:
        return focus_classes
    from .config import load_class_map
    cmap = load_class_map()
    merged: list[int] = []
    for raw_c in focus_classes:
        c_mapped = consolidate_class_index_for_technology(int(raw_c), module_type, consolidate=consolidate, class_map=cmap)
        if c_mapped not in merged:
            merged.append(c_mapped)
    return sorted(merged)


def consolidate_classwise_rows_for_technology(
    rows: list[dict[str, Any]],
    module_type: str | None,
    *,
    _source_override: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """Roll up any remapped source classes into their unified target class (hotspot or cell_failure) for Metrics."""
    if not rows:
        return rows
    if module_type in {"other", "mixed"}:
        return rows
    if module_type not in {"crystalline_silicon", "thin_film"}:
        # In combined 'all' technology runs, roll up only classes that are universally non-primary across both
        # technologies (preserving Thin-Film's standalone 'potential_induced_degradation' / Suspected Crack Module row).
        poly_all_sources = POLY_CONSOLIDATED_SOURCE_CLASSES & ALL_STAGE1_REMAPPED_SOURCE_CLASSES
        tf_all_sources = THIN_FILM_CONSOLIDATED_SOURCE_CLASSES & ALL_STAGE1_REMAPPED_SOURCE_CLASSES
        out_all = consolidate_classwise_rows_for_technology(
            rows, "crystalline_silicon", _source_override=poly_all_sources
        )
        return consolidate_classwise_rows_for_technology(
            out_all, "thin_film", _source_override=tf_all_sources
        )
    target_name, source_names = resolve_technology_class_consolidation(module_type)
    if _source_override is not None:
        source_names = _source_override
    if not target_name or not source_names:
        return rows
    target_row: dict[str, Any] | None = None
    donor_rows: list[dict[str, Any]] = []
    kept_rows: list[dict[str, Any]] = []
    for r in rows:
        cname = str(r.get("class_name") or "")
        if cname == target_name:
            target_row = dict(r)
            kept_rows.append(target_row)
        elif cname in source_names:
            if r.get("consolidated_into") and int(r.get("instances") or 0) <= 0:
                kept_rows.append(dict(r))
                continue
            if int(r.get("instances") or 0) > 0:
                donor_rows.append(r)
            zeroed = dict(r)
            zeroed["instances"] = 0
            zeroed["images"] = 0
            zeroed["present"] = False
            zeroed["precision"] = None
            zeroed["recall"] = None
            zeroed["map50"] = None
            zeroed["map50_95"] = None
            zeroed["consolidated_into"] = target_name
            kept_rows.append(zeroed)
        else:
            kept_rows.append(r)
    if target_row is not None and donor_rows:
        orig_target = dict(target_row)
        group = ([orig_target] if int(orig_target.get("instances") or 0) > 0 else []) + donor_rows
        tot_inst = sum(int(g.get("instances") or 0) for g in group)
        tot_imgs = sum(int(g.get("images") or 0) for g in group)
        target_row["instances"] = tot_inst
        target_row["images"] = max(int(target_row.get("images") or 0), tot_imgs)
        target_row["present"] = tot_inst > 0
        for mk in ("precision", "recall", "map50", "map50_95"):
            weighted = [(float(g[mk]), int(g.get("instances") or 0)) for g in group if g.get(mk) is not None and int(g.get("instances") or 0) > 0]
            if weighted:
                w_sum = sum(w for _, w in weighted)
                target_row[mk] = round(sum(val * w for val, w in weighted) / max(1, w_sum), 5)
    return kept_rows
