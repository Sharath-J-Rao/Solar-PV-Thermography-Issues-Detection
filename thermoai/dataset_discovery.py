"""Orthomosaic-to-GeoJSON folder discovery, pair stem matching, and technology detection helpers.

Extracted from ``thermoai/dataset_builder.py`` (REM-01c) to separate recursive folder discovery,
reflectance companion filtering, stem-based GeoJSON pairing, and technology inference from tile
rendering and YOLO-OBB dataset materialization while preserving 100% re-exports in
``thermoai.dataset_builder``.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .module_types import normalize_module_type


class DatasetBuildError(ValueError):
    """Raised for invalid input data or an unrecoverable dataset-build step."""


# GeoTIFF and JSON files are paired only within the same source folder. JSON metadata
# files are ignored unless they contain a GeoJSON-like FeatureCollection.
_RASTER_SUFFIXES = {".tif", ".tiff", ".btf", ".mbtiles"}
_JSON_SUFFIXES = {".json", ".geojson"}
_MAX_DISCOVERY_GEOJSON_BYTES = 1024 * 1024 * 1024


_REFLECTANCE_COMPANION_TOKENS = (
    "reflectance",
    "index_thermal",
    "thermal_index",
    "temp_map",
    "temperature_map",
    "celsius",
)


def _is_reflectance_companion_tif(path: Path) -> bool:
    stem_low = path.stem.casefold()
    return any(tok in stem_low for tok in _REFLECTANCE_COMPANION_TOKENS)


def _normalised_pair_stem(path: Path) -> str:
    """Normalise common export suffixes so orthomosaic/issue files can be paired."""
    stem = path.stem.casefold()
    stem = re.sub(r"(?:[_ .-](?:issues?|annotations?|labels?|geojson|features?))+$", "", stem)
    return re.sub(r"[^a-z0-9]+", "", stem)


def _ortho_and_issue_stripped_stem(path: Path) -> str:
    """Strip common Pix4D/Metashape/DJI/SenseHawk orthomosaic & issue suffixes (e.g. Site01_orthomosaic.tif <-> Site01_issues.geojson)."""
    stem = path.stem.casefold()
    stem = re.sub(
        r"(?:[_ .-]+(?:transparent[_ .-]+mosaic[_ .-]+group\d+|orthomosaics?|orthos?|mosaics?|rasters?|"
        r"thermals?|lwir|ir|rgb|maps?|actual[_ .-]+issues?|issues?|annotations?|labels?|geojson|"
        r"features?|detections?|defects?|anomalies|reviewed|exports?|results?))+$",
        "",
        stem,
    )
    stem = re.sub(
        r"^(?:(?:orthomosaics?|orthos?|thermals?|issues?|annotations?|labels?|detections?)[_ .-]+)+",
        "",
        stem,
    )
    # Standalone generic words ("orthomosaic", "issues") reduce to "" so ambiguous single-JSON folders never guess.
    cleaned = re.sub(r"[^a-z0-9]+", "", stem)
    if cleaned in {"orthomosaic", "orthomosaics", "ortho", "issue", "issues", "label", "labels", "annotation", "annotations", "detection", "detections"}:
        return ""
    return cleaned


def _block_stem(path: Path) -> str:
    # Survey exports may name a block M25-B25.tif / Block_05_ortho.tif and its labels M25-actual issues.json / Block_05_issues.geojson.
    stem = path.stem.casefold()
    match = re.fullmatch(r"m(\d+)(?:[-_ .]+(?:b\1|actual[-_ .]+issues?|orthomosaic|ortho|issues?))?", stem)
    if match:
        return "m" + match[1]
    blk = re.fullmatch(
        r"(?:block|blk|site|array|zone)[-_ .]*0*(\d+)(?:[-_ .]+(?:orthomosaic|ortho|thermal|mosaic|actual[-_ .]+issues?|issues?|annotations?|labels?|detections?))*",
        stem,
    )
    if blk:
        return f"blk{blk[1]}"
    return _ortho_and_issue_stripped_stem(path) or _normalised_pair_stem(path)


def _match_issue_files(tifs: list[Path], labels: list[Path]) -> dict[Path, Path]:
    """Pair only unique 1-to-1 candidates in both directions, strongest key first."""
    matched: dict[Path, Path] = {}
    used: set[Path] = set()
    for key in (lambda p: p.stem.casefold(), _normalised_pair_stem, _ortho_and_issue_stripped_stem, _block_stem):
        images: dict[str, list[Path]] = {}
        refs: dict[str, list[Path]] = {}
        for p in tifs:
            if p not in matched:
                images.setdefault(key(p), []).append(p)
        for p in labels:
            if p not in used:
                refs.setdefault(key(p), []).append(p)
        for name, group in images.items():
            candidates = refs.get(name, [])
            if name and len(group) == len(candidates) == 1:
                matched[group[0]] = candidates[0]
                used.add(candidates[0])
    return matched


def _is_issue_geojson(path: Path) -> bool:
    """Return True only for regular FeatureCollection JSON/GeoJSON files accepted by _load_geojson."""
    if not is_regular_nonsymlink_file(path):
        return False
    try:
        st_size = int(path.stat().st_size)
        if st_size <= 2 or st_size > _MAX_DISCOVERY_GEOJSON_BYTES:
            return False
        with path.open("rb") as stream:
            head_raw = stream.read(4096)
            head = head_raw.lstrip(b"\xef\xbb\xbf \t\r\n")
        if not head or head[0:1] != b"{":
            return False
        if st_size > 16384:
            # Fast peek avoids multi-second json.loads() on huge Master GeoJSONs during folder discovery.
            h_low = head.lower()
            if b'"features"' in h_low and b'"featurecollection"' in h_low:
                return True
            with path.open("rb") as stream:
                stream.seek(max(0, st_size - 512))
                tail_low = stream.read(512).lower()
            if b'"featurecollection"' in (h_low + tail_low) and b'"features"' in (h_low + tail_low):
                return True
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    features = data.get("features")
    if isinstance(features, list):
        geo_type = str(data.get("type") or "FeatureCollection").casefold()
        return geo_type in {"featurecollection", "geojson"}
    return False


def _explicit_folder_technology(name: str) -> str | None:
    """Return canonical technology when a folder name explicitly declares one."""
    try:
        tech = normalize_module_type(name, allow_mixed=True)
    except ValueError:
        return None
    return tech if tech in {"crystalline_silicon", "thin_film", "mixed", "other"} else None


def discover_orthomosaic_geojson_pairs(source_root: str | Path, *,
                                       exclude_root: str | Path | None = None,
                                       target_module_type: str | None = None,
                                       cancel_check: Callable[[], None] | None = None,
                                       master_geojson_path: str | Path | None = None,
                                       allow_folder_master_geojson: bool = False,
                                       selected_tif_paths: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
    """Find TIFF + issue-GeoJSON pairs in the selected folder and its subfolders.

    Files are paired within their containing folder only. A unique TIFF + unique
    FeatureCollection JSON is paired automatically; otherwise matching normalised
    stems are used. Ambiguous folders are reported instead of guessing.
    """
    raw_root = Path(source_root).expanduser()
    if is_link_or_reparse_point(raw_root):
        raise DatasetBuildError("Selected source root must not be a symbolic link")
    root = raw_root.resolve(strict=True)
    if not root.is_dir():
        raise DatasetBuildError(f"Selected source root is not a regular directory: {root}")
    excluded = None
    if exclude_root:
        try:
            excluded = Path(exclude_root).expanduser().resolve()
        except OSError:
            excluded = None
        if excluded == root or (excluded is not None and root in excluded.parents):
            raise DatasetBuildError("Dataset output folder must be outside the selected source folder")

    pairs: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    filtered_technology_folders: list[str] = []
    filter_tech = (
        target_module_type
        if target_module_type in {"crystalline_silicon", "thin_film", "other"}
        else None
    )
    root_explicit_tech = _explicit_folder_technology(root.name)
    if (
        filter_tech is not None
        and root_explicit_tech in {"crystalline_silicon", "thin_film"}
        and root_explicit_tech != filter_tech
    ):
        filtered_technology_folders.append(str(root))
        return {
            "source_root": str(root),
            "pairs": [],
            "skipped_folders": [],
            "filtered_technology_folders": filtered_technology_folders,
        }

    resolved_master_geo: Path | None = None
    if master_geojson_path is not None and str(master_geojson_path).strip():
        mg_cand = Path(str(master_geojson_path).strip()).expanduser()
        if is_link_or_reparse_point(mg_cand) or not mg_cand.is_file():
            raise DatasetBuildError(f"Master GeoJSON file not found or invalid: {master_geojson_path}")
        if not _is_issue_geojson(mg_cand):
            raise DatasetBuildError(f"Master GeoJSON is not a valid GeoJSON FeatureCollection: {master_geojson_path}")
        resolved_master_geo = mg_cand.resolve(strict=True)
    folder_master_geo: dict[Path, Path] = {}

    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        if cancel_check is not None:
            cancel_check()
        folder = Path(current)
        safe_directories: list[str] = []
        for dirname in directories:
            child = folder / dirname
            try:
                resolved_child = child.resolve(strict=True)
            except OSError:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/dataset_builder.py:2273", exc_info=True)
                continue
            if is_link_or_reparse_point(child) or is_link_or_reparse_point(resolved_child):
                continue
            if excluded is not None and (resolved_child == excluded or excluded in resolved_child.parents):
                continue
            if dirname.startswith(".") or dirname.casefold() in {".git", "__pycache__", "node_modules"}:
                continue
            if filter_tech is not None:
                dir_tech = _explicit_folder_technology(dirname)
                if dir_tech in {"crystalline_silicon", "thin_film"} and dir_tech != filter_tech:
                    filtered_technology_folders.append(str(child))
                    continue
                if dir_tech == "other" and filter_tech in {"crystalline_silicon", "thin_film"}:
                    filtered_technology_folders.append(str(child))
                    continue
            safe_directories.append(dirname)
        directories[:] = safe_directories

        raw_tif_files = sorted((folder / name for name in filenames
                                if Path(name).suffix.casefold() in _RASTER_SUFFIXES
                                and not is_link_or_reparse_point(folder / name)), key=lambda p: p.name.casefold())
        json_files = sorted((folder / name for name in filenames
                             if Path(name).suffix.casefold() in _JSON_SUFFIXES
                             and not is_link_or_reparse_point(folder / name)), key=lambda p: p.name.casefold())
        geojson_files = [path for path in json_files if _is_issue_geojson(path)]
        geo_stems_cf = {g.stem.casefold() for g in geojson_files}
        # Exclude sibling *_reflectance / *_index_thermal companion maps unless explicitly paired by exact stem
        non_refl_tifs = [p for p in raw_tif_files if not _is_reflectance_companion_tif(p) or p.stem.casefold() in geo_stems_cf]
        tif_files = non_refl_tifs if non_refl_tifs else raw_tif_files
        if allow_folder_master_geojson and len(geojson_files) == 1:
            folder_master_geo[folder] = geojson_files[0].resolve()
        if not tif_files and not geojson_files:
            continue
        if not tif_files and geojson_files and (resolved_master_geo is not None or (allow_folder_master_geojson and len(geojson_files) == 1)):
            # Folder holds a master GeoJSON for child subfolders; do not report a false "Incomplete pair" skip.
            continue
        folder_pairs: list[tuple[Path, Path]] = []
        used_json: set[Path] = set()
        unmatched_tifs: list[Path] = []
        if resolved_master_geo is not None:
            folder_pairs = [(tif, resolved_master_geo) for tif in tif_files]
        elif len(tif_files) == 1 and len(geojson_files) == 1:
            folder_pairs = [(tif_files[0], geojson_files[0])]
            used_json.add(geojson_files[0])
        elif tif_files and geojson_files:
            matched = _match_issue_files(tif_files, geojson_files)
            folder_pairs = [(tif, matched[tif]) for tif in tif_files if tif in matched]
            used_json.update(matched.values())
            unmatched_tifs = [tif for tif in tif_files if tif not in matched]
            if allow_folder_master_geojson and len(geojson_files) == 1 and (not folder_pairs or unmatched_tifs):
                # Single folder-level Master GeoJSON applies to all GeoTIFF blocks in this folder.
                folder_pairs = [(tif, geojson_files[0]) for tif in tif_files]
                unmatched_tifs = []
            if not folder_pairs:
                relative = folder.relative_to(root).as_posix() or "."
                skipped.append({
                    "folder": str(folder),
                    "relative_folder": relative,
                    "reason": (f"Ambiguous pairing: found {len(tif_files)} GeoTIFF(s) and "
                               f"{len(geojson_files)} GeoJSON file(s) with no matching stems. "
                               "Use matching file names or put each pair in its own folder."),
                })
                continue
            if unmatched_tifs:
                relative = folder.relative_to(root).as_posix() or "."
                skipped.append({
                    "folder": str(folder),
                    "relative_folder": relative,
                    "reason": (
                        f"Paired {len(folder_pairs)} matching file(s); skipped {len(unmatched_tifs)} "
                        f"unmatched GeoTIFF(s): {', '.join(p.name for p in unmatched_tifs[:5])}."
                    ),
                })
        else:
            inherited_master: Path | None = None
            if allow_folder_master_geojson and tif_files and not geojson_files:
                anc = folder.parent
                while True:
                    if anc in folder_master_geo:
                        inherited_master = folder_master_geo[anc]
                        break
                    if anc == root or root not in anc.parents:
                        break
                    anc = anc.parent
            if inherited_master is not None:
                folder_pairs = [(tif, inherited_master) for tif in tif_files]
            else:
                relative = folder.relative_to(root).as_posix() or "."
                skipped.append({
                    "folder": str(folder),
                    "relative_folder": relative,
                    "reason": (f"Incomplete pair: found {len(tif_files)} GeoTIFF(s) and "
                               f"{len(geojson_files)} valid issue GeoJSON file(s)."),
                })
                continue

        relative = folder.relative_to(root).as_posix() or "."
        for tif, geojson in folder_pairs:
            pairs.append({
                "source_folder": str(folder),
                "relative_folder": relative,
                "tif_path": str(tif.resolve()),
                "geojson_path": str(geojson.resolve()),
            })

    if selected_tif_paths:
        allowed_tifs_cf = {
            str(Path(str(p)).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
            for p in selected_tif_paths if str(p).strip()
        }
        if allowed_tifs_cf:
            pairs = [
                item for item in pairs
                if str(Path(item["tif_path"]).resolve(strict=False)).replace("\\", "/").casefold() in allowed_tifs_cf
            ]
    pairs.sort(key=lambda item: (item["relative_folder"].casefold(), item["tif_path"].casefold()))
    return {"source_root": str(root), "pairs": pairs, "skipped_folders": skipped, "filtered_technology_folders": filtered_technology_folders}


def _module_type_for_source_pair(
    source_root: Path,
    pair: dict[str, str],
    fallback_module_type: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve a pair's technology from a named ancestor folder; never infer from pixels."""
    try:
        root_type = normalize_module_type(source_root.name, allow_mixed=True)
    except ValueError:
        root_type = None
    relative = Path(str(pair.get("relative_folder") or "."))
    candidates: list[str] = []
    # Include the selected root itself as an ancestor marker, but still inspect
    # descendants so selecting `poly` cannot hide a conflicting `thin_film`
    # folder nested below it.
    if root_type in {"crystalline_silicon", "thin_film", "mixed", "other"}:
        candidates.append(root_type)
    for part in relative.parts:
        try:
            candidate = normalize_module_type(part, allow_mixed=True)
        except ValueError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/dataset_builder.py:2413", exc_info=True)
            continue
        if candidate in {"crystalline_silicon", "thin_film", "mixed", "other"}:
            candidates.append(candidate)
    unique = set(candidates)
    if len(unique) > 1:
        return None, "Conflicting module-technology folders were found in this source path. Keep each source under only one poly or thin_film folder."
    if not unique:
        if fallback_module_type:
            return fallback_module_type, None
        return None, (
            "Module technology is not identified by the source folder. Place this site under a 'poly' "
            "or 'thin_film' folder, or select a default module technology in Make Dataset."
        )
    module_type = next(iter(unique))
    if module_type == "mixed":
        return None, "Mixed sites are supported for inference, but must be split into separate poly and thin_film source folders before creating training datasets."
    return module_type, None
