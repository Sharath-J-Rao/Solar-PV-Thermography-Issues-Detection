"""Batch folder orthomosaic detection + GeoJSON comparison and automatic missed-issue import."""
from __future__ import annotations
import logging

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
import hashlib
import re
import uuid

from .config import canonical_class_entries, load_class_map
from .dataset_builder import (
    _is_issue_geojson,
    _explicit_folder_technology,
    _match_issue_files,
)
from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .inference import (
    InferenceConfig,
    InferenceMode,
    InferencePipeline,
    consolidate_detections_for_module_type,
)
from .inference_job_runner import _asset_result_payload
from .missed_geojson_import import import_missed_issues_from_geojson
from .module_types import module_type_warning, normalize_module_type
from .store import SQLiteStore


class BatchDetectCompareError(ValueError):
    """Raised when a batch orthomosaic + GeoJSON folder cannot be processed safely."""


_BATCH_EXCLUDED_DIRS: frozenset[str] = frozenset({
    ".git", "__pycache__", "node_modules", ".venv", "venv", "venv_vlm_lora",
    "runs", "models", "cache", "logs", "exports", "images", "labels", "masks",
    "crops", "overviews", "annotated_images", "issue_images",
    "gray scale", "grayscale", "gray_scale", "dist", "build",
})

_REFLECTANCE_NAME_TOKENS = (
    "reflectance",
    "index_thermal",
    "thermal_index",
    "temp_map",
    "temperature_map",
    "celsius",
)


def _is_probable_reflectance_companion(path: Path) -> bool:
    stem_low = path.stem.casefold()
    return any(tok in stem_low for tok in _REFLECTANCE_NAME_TOKENS)


def _infer_pair_module_type(root: Path, pair: dict[str, str], default_module_type: str | None) -> str | None:
    """Infer module technology from folder ancestry first, then fallback to operator's selection."""
    rel = Path(pair.get("relative_folder") or ".")
    parts = [root.name, *(rel.parts if str(rel) != "." else ())]
    found: list[str] = []
    for part in parts:
        tech = _explicit_folder_technology(part)
        if tech in {"crystalline_silicon", "thin_film", "mixed"} and tech not in found:
            found.append(tech)
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        return "mixed"
    if default_module_type and str(default_module_type).strip():
        return normalize_module_type(default_module_type, allow_mixed=True)
    return None


def _find_optional_sibling_reflectance(tif_path: Path) -> str | None:
    """If the folder has an unambiguous sibling `*_reflectance*.tif` / `*_index_thermal*.tif`, return it."""
    if _is_probable_reflectance_companion(tif_path):
        return None
    folder = tif_path.parent
    try:
        candidates = [
            p for p in folder.iterdir()
            if p != tif_path
            and p.is_file()
            and not is_link_or_reparse_point(p)
            and p.suffix.casefold() in {".tif", ".tiff", ".btf"}
            and _is_probable_reflectance_companion(p)
        ]
    except OSError:
        return None
    if len(candidates) == 1:
        return str(candidates[0].resolve())
    stem_prefix = tif_path.stem.casefold().split("_ortho")[0].split("-ortho")[0]
    prefixed = [p for p in candidates if stem_prefix and p.stem.casefold().startswith(stem_prefix)]
    if len(prefixed) == 1:
        return str(prefixed[0].resolve())
    return None


def _discover_tifs_with_single_master_geojson(root: Path, master_geo: Path) -> list[dict[str, str]]:
    """Pair every non-reflectance orthomosaic (.tif/.tiff/.btf) under root with one shared Master GeoJSON."""
    import os as _os
    pairs_out: list[dict[str, str]] = []
    for cur, dirs, files in _os.walk(root, topdown=True, followlinks=False):
        folder = Path(cur)
        dirs[:] = [
            d for d in sorted(dirs)
            if not d.startswith(".")
            and not d.casefold().startswith(".building")
            and d.casefold() not in _BATCH_EXCLUDED_DIRS
            and not is_link_or_reparse_point(folder / d)
        ]
        tifs = sorted(
            (folder / fn for fn in files if Path(fn).suffix.casefold() in {".tif", ".tiff", ".btf", ".mbtiles"} and not is_link_or_reparse_point(folder / fn)),
            key=lambda p: p.name.casefold(),
        )
        for tif_p in tifs:
            if _is_probable_reflectance_companion(tif_p):
                continue
            rel_f = "." if folder == root else folder.relative_to(root).as_posix()
            pairs_out.append({
                "source_folder": str(folder),
                "relative_folder": rel_f,
                "tif_path": str(tif_p.resolve()),
                "geojson_path": str(master_geo.resolve()),
            })
    return pairs_out


def discover_batch_detect_pairs(
    source_root: str | Path,
    *,
    default_module_type: str | None = None,
    master_geojson_path: str | Path | None = None,
    selected_tif_paths: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Recursively discover orthomosaic + reference-GeoJSON pairs, supporting a single Master GeoJSON for all sites."""
    norm_default: str | None = None
    if default_module_type is not None and str(default_module_type).strip():
        try:
            norm_default = normalize_module_type(str(default_module_type), allow_mixed=True)
        except ValueError as exc:
            raise BatchDetectCompareError(str(exc)) from exc

    raw_root = Path(source_root).expanduser()
    if is_link_or_reparse_point(raw_root) or not raw_root.is_dir():
        raise BatchDetectCompareError(f"Selected source root is not a regular directory: {source_root}")
    root = raw_root.resolve(strict=True)

    resolved_master: Path | None = None
    if master_geojson_path and str(master_geojson_path).strip():
        mg = Path(str(master_geojson_path).strip()).expanduser()
        if is_link_or_reparse_point(mg) or not _is_issue_geojson(mg):
            raise BatchDetectCompareError(f"Master GeoJSON file not found or invalid: {master_geojson_path}")
        resolved_master = mg.resolve(strict=True)

    if resolved_master is not None:
        raw_pairs = _discover_tifs_with_single_master_geojson(root, resolved_master)
        skipped: list[dict[str, Any]] = []
    else:
        # Walk root and all subfolders: each subfolder may have 1+ orthomosaics and 0 or 1 optional GeoJSON.
        import os as _os
        raw_pairs = []
        skipped = []
        # Track single master GeoJSON per folder so nested subfolders inherit their nearest ancestor's master GeoJSON.
        folder_master_geo: dict[Path, Path] = {}
        for cur, dirs, files in _os.walk(root, topdown=True, followlinks=False):
            folder = Path(cur)
            dirs[:] = [
                d for d in sorted(dirs)
                if not d.startswith(".")
                and not d.casefold().startswith(".building")
                and d.casefold() not in _BATCH_EXCLUDED_DIRS
                and not is_link_or_reparse_point(folder / d)
            ]
            geos = sorted(
                (
                    folder / fn for fn in files
                    if Path(fn).suffix.casefold() in {".geojson", ".json"}
                    and _is_issue_geojson(folder / fn)
                ),
                key=lambda p: p.name.casefold(),
            )
            if len(geos) == 1:
                folder_master_geo[folder] = geos[0].resolve(strict=True)

            tifs = sorted(
                (
                    folder / fn for fn in files
                    if Path(fn).suffix.casefold() in {".tif", ".tiff", ".btf", ".mbtiles"}
                    and not is_link_or_reparse_point(folder / fn)
                    and not _is_probable_reflectance_companion(folder / fn)
                ),
                key=lambda p: p.name.casefold(),
            )
            if not tifs:
                continue

            # Nearest ancestor (from folder up to root) that has a single master GeoJSON
            inherited_master: Path | None = None
            anc = folder.parent
            while True:
                if anc in folder_master_geo:
                    inherited_master = folder_master_geo[anc]
                    break
                if anc == root or root not in anc.parents:
                    break
                anc = anc.parent

            rel_f = "." if folder == root else folder.relative_to(root).as_posix()
            matches = _match_issue_files(tifs, geos) if len(geos) > 1 else {}
            for tif_p in tifs:
                matched_geo: Path | None = None
                is_folder_master = False
                if len(geos) == 1:
                    matched_geo = geos[0].resolve(strict=True)
                    is_folder_master = len(tifs) > 1
                elif len(geos) > 1:
                    if tif_p not in matches:
                        skipped.append({
                            "folder": str(folder), "relative_folder": rel_f,
                            "reason": f"Ambiguous pairing for {tif_p.name}. Use matching stems or select a master GeoJSON.",
                        })
                        continue
                    matched_geo = matches[tif_p].resolve(strict=True)
                elif inherited_master is not None:
                    matched_geo = inherited_master
                    is_folder_master = True
                raw_pairs.append({
                    "source_folder": str(folder),
                    "relative_folder": rel_f,
                    "tif_path": str(tif_p.resolve(strict=True)),
                    "geojson_path": str(matched_geo) if matched_geo is not None else None,
                    "master_geojson": is_folder_master,
                })

    allowed_tifs_cf: set[str] | None = None
    if selected_tif_paths:
        parsed_sels = {
            str(Path(str(p)).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
            for p in selected_tif_paths if str(p).strip()
        }
        if parsed_sels:
            allowed_tifs_cf = parsed_sels
    enriched_pairs: list[dict[str, Any]] = []
    for pair in raw_pairs:
        if allowed_tifs_cf is not None:
            cand_cf = str(Path(pair["tif_path"]).resolve(strict=False)).replace("\\", "/").casefold()
            if cand_cf not in allowed_tifs_cf:
                continue
        tif_p = Path(pair["tif_path"])
        raw_geo = pair.get("geojson_path")
        geo_p = Path(raw_geo) if raw_geo else None
        if _is_probable_reflectance_companion(tif_p):
            if geo_p is None or geo_p.stem.casefold() != tif_p.stem.casefold():
                continue
        eff_mod = _infer_pair_module_type(root, pair, norm_default)
        if not eff_mod:
            skipped.append({
                "folder": pair["source_folder"],
                "relative_folder": pair["relative_folder"],
                "reason": (
                    f"Module technology is not identified for {tif_p.name}. "
                    "Select a PV module technology or place sites under poly/ or thin_film/ subfolders."
                ),
            })
            continue
        refl_sibling = _find_optional_sibling_reflectance(tif_p)
        rel_folder = pair.get("relative_folder") or "."
        site_label = f"{rel_folder}/{tif_p.name}" if rel_folder != "." else tif_p.name
        enriched_pairs.append({
            "site_label": site_label,
            "source_folder": pair["source_folder"],
            "relative_folder": rel_folder,
            "tif_path": str(tif_p),
            "tif_name": tif_p.name,
            "geojson_path": str(geo_p) if geo_p is not None else None,
            "geojson_name": geo_p.name if geo_p is not None else None,
            "master_geojson": bool(resolved_master is not None or pair.get("master_geojson")),
            "reflectance_map_path": refl_sibling,
            "module_type": eff_mod,
        })

    return {
        "source_root": str(root),
        "default_module_type": norm_default,
        "master_geojson_path": str(resolved_master) if resolved_master else None,
        "pair_count": len(enriched_pairs),
        "pairs": enriched_pairs,
        "skipped_count": len(skipped),
        "skipped_folders": skipped,
    }



_MASTER_GEOJSON_SPATIAL_CACHE: dict[tuple[str, int, int, str, str], dict[str, Any]] = {}


def _filter_geojson_to_raster_bounds(
    geojson_path: Path,
    tif_path: Path,
    out_dir: Path,
    *,
    geojson_crs: str | None = None,
) -> Path:
    """Clip a master/block GeoJSON to features intersecting the target block raster's CRS bounds."""
    try:
        import hashlib as _hashlib
        import json as _json
        import rasterio
        from pyproj import CRS
        from shapely.geometry import Polygon, shape
        from shapely.ops import transform as shp_transform
        from .dataset_builder import _geojson_crs
        from .missed_geojson_import import _first_sample_coord
        from .obb import _spatial_candidates, _spatial_index

        geo_resolved = geojson_path.resolve()
        g_stat = geo_resolved.stat()
        with rasterio.open(tif_path) as ds:
            if ds.crs is None:
                raise ValueError("The target raster has no CRS")
            raster_crs = CRS.from_user_input(ds.crs)
            raster_box = Polygon([ds.transform * xy for xy in (
                (0, 0), (ds.width, 0), (ds.width, ds.height), (0, ds.height)
            )])

        explicit_override = geojson_crs.strip() if isinstance(geojson_crs, str) and geojson_crs.strip() else ""
        mem_key = (str(geo_resolved), int(g_stat.st_mtime_ns), int(g_stat.st_size), explicit_override, raster_crs.to_string())
        cached_entry = _MASTER_GEOJSON_SPATIAL_CACHE.get(mem_key)

        if cached_entry is None:
            # HR-63-BATCH-PERF: Parse, project, and STRtree-index a Master GeoJSON ONCE across all 100 sites.
            raw = _json.loads(geojson_path.read_text(encoding="utf-8-sig"))
            if not isinstance(raw, dict) or not isinstance(raw.get("features"), list):
                raise ValueError("Expected a GeoJSON feature collection")
            features = raw["features"]
            if not features:
                return geojson_path
            sample_xy = _first_sample_coord(features)
            if explicit_override:
                input_crs = CRS.from_user_input(explicit_override)
            elif sample_xy is not None and (abs(sample_xy[0]) > 180.0 or abs(sample_xy[1]) > 90.0) and raster_crs.is_projected:
                try:
                    declared_cand = _geojson_crs(raw, None)
                    input_crs = raster_crs if declared_cand.is_geographic else declared_cand
                except Exception:
                    input_crs = raster_crs
            else:
                try:
                    input_crs = _geojson_crs(raw, None)
                except Exception:
                    input_crs = CRS.from_epsg(4326)
            from .geo import create_accurate_transformer as _create_accurate_transformer
            transformer = (
                _create_accurate_transformer(input_crs, raster_crs).transform
                if input_crs != raster_crs else None
            )
            valid_feats: list[dict[str, Any]] = []
            proj_geoms: list[Any] = []
            for feat in features:
                geom = (feat or {}).get("geometry")
                if not geom:
                    continue
                try:
                    shp = shape(geom)
                    if transformer is not None:
                        shp = shp_transform(transformer, shp)
                    valid_feats.append(feat)
                    proj_geoms.append(shp)
                except Exception:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/batch_detect_compare.py:372", exc_info=True)
                    continue
            tree, id_map, wkb_map, tree_indices = _spatial_index(proj_geoms)
            raw_shell = {k: v for k, v in raw.items() if k != "features"}
            cached_entry = {
                "raw_shell": raw_shell,
                "input_crs": input_crs,
                "valid_feats": valid_feats,
                "proj_geoms": proj_geoms,
                "tree": tree,
                "id_map": id_map,
                "wkb_map": wkb_map,
                "tree_indices": tree_indices,
            }
            if len(_MASTER_GEOJSON_SPATIAL_CACHE) >= 6:
                _MASTER_GEOJSON_SPATIAL_CACHE.clear()
            _MASTER_GEOJSON_SPATIAL_CACHE[mem_key] = cached_entry

        raw = cached_entry["raw_shell"]
        input_crs = cached_entry["input_crs"]
        valid_feats = cached_entry["valid_feats"]
        proj_geoms = cached_entry["proj_geoms"]
        if cached_entry["tree"] is not None:
            cand_idxs = _spatial_candidates(
                cached_entry["tree"], cached_entry["id_map"], cached_entry["wkb_map"],
                cached_entry["tree_indices"], raster_box, len(proj_geoms),
            )
            kept = [valid_feats[idx] for idx in sorted(cand_idxs) if 0 <= idx < len(proj_geoms) and proj_geoms[idx].intersects(raster_box)]
        else:
            kept = [feat for feat, shp in zip(valid_feats, proj_geoms) if shp.intersects(raster_box)]
        # HR-74-MASTER-GEOJSON-CLIP-RETURN-FIX: Always write and return clipped_path for both STRtree and fallback paths.
        clipped_dir = out_dir / ".clipped_master_geojson"
        clipped_dir.mkdir(parents=True, exist_ok=True)
        from .export import _atomic_write_json
        cache_key = (str(tif_path.resolve()), str(geojson_path.resolve()), str(input_crs))
        path_digest = _hashlib.sha256(_json.dumps(cache_key).encode()).hexdigest()[:16]
        clipped_path = clipped_dir / f"{tif_path.stem}_{path_digest}_{geojson_path.stem[:32]}.geojson"
        clipped = {**raw, "features": kept}
        _atomic_write_json(clipped_path, clipped)
        return clipped_path
    except Exception as exc:
        raise BatchDetectCompareError(f"Cannot filter master GeoJSON for {tif_path.name}: {exc}") from exc


def export_batch_site(
    store: SQLiteStore, app_home: Path, project_id: str, run_id: str, job_id: str,
    asset: dict[str, Any], site_label: str, *, fast_batch_export: bool = False,
    issues_sha256: str | None = None,
) -> dict[str, Any]:
    """Export the persisted, post-comparison rows for one orthomosaic site."""
    from .export import create_orthomosaic_detection_zip

    stem = Path(asset["asset_path"]).stem
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", stem).strip(" ._-")[:80] or "site_detections"
    if re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9]", base, re.I):
        base = "_" + base
    # HR-60-RERUN-REPLACE: Deterministic path_tag per normalized orthomosaic path overwrites stale ZIPs on re-run
    # while keeping identically named TIFFs in distinct folders collision-free.
    norm_asset_path = str(Path(str(asset["asset_path"])).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
    tag_seed = f"{norm_asset_path}|{str(issues_sha256).strip().lower()}" if (issues_sha256 and str(issues_sha256).strip()) else norm_asset_path
    path_tag = hashlib.sha256(tag_seed.encode("utf-8")).hexdigest()[:10]
    exports_dir = app_home / "projects" / project_id / "exports"
    archive = exports_dir / f"{base}_{path_tag}_batch_detections.zip"
    rows = store.list_detections(run_id, limit=-1, include_retired=False, include_excluded=False)
    metadata = {
        "job_id": job_id,
        "run_id": run_id,
        "project_id": project_id,
        "site_label": site_label,
        "lightweight_batch_export": bool(fast_batch_export),
    }
    output = create_orthomosaic_detection_zip(
        [{**asset, "detections": rows}],
        output_path=archive,
        archive_root_name=base,
        metadata=metadata,
        max_crops=(0 if fast_batch_export else None),
        include_overview=False,
    )
    export_id = store.register_export(
        project_id, "image_detection_zip", archive, run_id=run_id, job_id=job_id, sha256=output["sha256"],
        metadata={**metadata, "file_name": output["file_name"], "detection_count": output["detection_count"]},
    )
    if hasattr(store, "supersede_prior_batch_runs_for_asset"):
        try:
            store.supersede_prior_batch_runs_for_asset(
                project_id,
                str(asset["asset_path"]),
                keep_run_id=str(run_id),
                keep_job_id=str(job_id),
                exports_dir=exports_dir,
                keep_export_path=archive,
                issues_sha256=issues_sha256,
            )
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal supersede cleanup skip", exc_info=True)
    output.pop("output_path", None)
    return {
        **output,
        "export_id": export_id,
        "storage_name": archive.name,
        "lightweight_batch_export": bool(fast_batch_export),
        "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
    }


def run_batch_folder_detect_and_compare(
    *,
    store: SQLiteStore,
    app_home: Path,
    source_root: str | Path,
    module_type: str | None = None,
    master_geojson_path: str | Path | None = None,
    detector_fn: Callable[[Any], list[Any]] | None = None,
    weights_path: str | Path | None = None,
    conf: float = 0.25,
    iou: float = 0.45,
    tile_width: int = 1024,
    tile_height: int = 1024,
    overlap: float = 0.20,
    tile_batch_size: int | None = None,
    class_agnostic_nms: bool = True,
    consolidate_technology_classes: bool = True,
    force_grayscale: bool = False,
    thermal_contrast_normalization: bool = False,
    thermal_contrast_method: str = "none",
    thermal_contrast_tables_only: bool = False,
    hybrid_missed_defect_pipeline: bool = False,
    pass2_conf_floor: float = 0.12,
    pass2_min_delta_t_c: float = 2.5,
    auto_add_missed: bool = True,
    review_geojson_only: bool = False,
    reward_matched_positives: bool = True,
    penalize_unmatched_false_positives: bool = False,
    exclude_hotspots_from_2x_weight: bool = True,
    geojson_crs: str | None = None,
    match_same_class_only: bool = False,
    include_layout_features: bool = False,
    refresh_detection_module_association: Callable[[str, str], Any] | None = None,
) -> dict[str, Any]:
    """Run orthomosaic detection + GeoJSON missed-issue comparison across all discovered pairs in a folder."""
    discovery = discover_batch_detect_pairs(source_root, default_module_type=module_type, master_geojson_path=master_geojson_path)
    pairs = discovery["pairs"]
    if not pairs:
        raise BatchDetectCompareError(
            "No valid orthomosaic + GeoJSON pairs were found in the selected folder. "
            f"Skipped folders: {discovery['skipped_count']}."
        )

    cmap = load_class_map()
    class_entries = sorted(canonical_class_entries(), key=lambda item: int(item["model_index"]))
    project = store.ensure_default_project()
    project_id = str(project["id"])

    adapter: Any = None
    resolved_weights_str: str | None = None
    from .inference_job_runner import resolve_vram_aware_batch_size
    from .settings import resolve_device
    resolved_device = resolve_device("auto")
    eff_tile_batch = max(1, min(64, int(tile_batch_size) if tile_batch_size is not None else resolve_vram_aware_batch_size(32, resolved_device)))
    if detector_fn is None:
        if not weights_path:
            raise BatchDetectCompareError("Select a trained YOLO26-OBB .pt or .onnx model before running batch detection.")
        wp = Path(weights_path).expanduser()
        if is_link_or_reparse_point(wp) or not is_regular_nonsymlink_file(wp) or wp.suffix.lower() not in {".pt", ".onnx"}:
            raise BatchDetectCompareError(f"Valid .pt or .onnx model weights not found: {weights_path}")
        resolved_weights_str = str(wp.resolve())
        if wp.suffix.lower() == ".onnx":
            from .onnx_detector import ONNXRuntimeOBBAdapter
            adapter = ONNXRuntimeOBBAdapter(
                str(wp),
                class_map=cmap,
                prefer_cuda=str(resolved_device).lower() not in {"cpu", "mps"},
                execution_provider="auto",
                max_batch_size=eff_tile_batch,
            )
            adapter.load()
        else:
            from .yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig
            adapter = YOLO26OBBAdapter(YOLO26OBBConfig(imgsz=(tile_height, tile_width), device=resolved_device))
            adapter.build_model(weights=str(wp), strict_variant=False)

    site_results: list[dict[str, Any]] = []
    failed_sites: list[dict[str, Any]] = []
    total_detected = 0
    total_matched_in_geojson = 0
    total_missed_added = 0

    try:
        return _execute_batch_sites_loop(
            pairs=pairs, discovery=discovery, store=store, app_home=app_home, project_id=project_id,
            cmap=cmap, class_entries=class_entries, adapter=adapter, detector_fn=detector_fn,
            resolved_weights_str=resolved_weights_str, weights_path=weights_path,
            conf=conf, iou=iou, tile_width=tile_width, tile_height=tile_height, overlap=overlap,
            eff_tile_batch=eff_tile_batch, class_agnostic_nms=class_agnostic_nms,
            consolidate_technology_classes=consolidate_technology_classes, force_grayscale=force_grayscale,
            thermal_contrast_normalization=thermal_contrast_normalization,
            thermal_contrast_method=thermal_contrast_method,
            thermal_contrast_tables_only=thermal_contrast_tables_only,
            hybrid_missed_defect_pipeline=hybrid_missed_defect_pipeline,
            pass2_conf_floor=pass2_conf_floor, pass2_min_delta_t_c=pass2_min_delta_t_c,
            auto_add_missed=auto_add_missed, review_geojson_only=review_geojson_only,
            reward_matched_positives=reward_matched_positives,
            penalize_unmatched_false_positives=penalize_unmatched_false_positives,
            exclude_hotspots_from_2x_weight=exclude_hotspots_from_2x_weight,
            geojson_crs=geojson_crs, match_same_class_only=match_same_class_only,
            include_layout_features=include_layout_features,
            refresh_detection_module_association=refresh_detection_module_association,
            site_results=site_results, failed_sites=failed_sites,
            total_detected=total_detected, total_matched_in_geojson=total_matched_in_geojson,
            total_missed_added=total_missed_added,
        )
    finally:
        if adapter is not None and hasattr(adapter, "close"):
            try:
                adapter.close()
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 494", exc_info=True)
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 500", exc_info=True)


def _execute_batch_sites_loop(
    *, pairs, discovery, store, app_home, project_id, cmap, class_entries, adapter, detector_fn,
    resolved_weights_str, weights_path, conf, iou, tile_width, tile_height, overlap, eff_tile_batch,
    class_agnostic_nms, consolidate_technology_classes, force_grayscale, thermal_contrast_normalization,
    thermal_contrast_method, thermal_contrast_tables_only, hybrid_missed_defect_pipeline,
    pass2_conf_floor, pass2_min_delta_t_c, auto_add_missed, review_geojson_only, reward_matched_positives,
    penalize_unmatched_false_positives, exclude_hotspots_from_2x_weight, geojson_crs, match_same_class_only,
    include_layout_features, refresh_detection_module_association, site_results, failed_sites,
    total_detected, total_matched_in_geojson, total_missed_added,
) -> dict[str, Any]:
    scored_sites: list[dict[str, Any]] = []
    for site_idx, pair in enumerate(pairs, start=1):
        tif_path = Path(pair["tif_path"])
        geojson_path = Path(pair["geojson_path"]) if pair.get("geojson_path") else None
        pair_mod = str(pair["module_type"])
        refl_path = pair.get("reflectance_map_path")

        if detector_fn is not None:
            raw_pred_fn = detector_fn
            batch_pred_fn = None
        else:
            if adapter is None:
                raise RuntimeError("Detector adapter is required when detector_fn is not provided.")
            def raw_pred_fn(tile_img: Any) -> Any:
                return adapter.predict(tile_img, conf=conf, iou=iou)
            def _predict_tile_batch(tile_imgs: list[Any], _mod: str = pair_mod) -> list[list[Any]]:
                return [
                    consolidate_detections_for_module_type(
                        list(dets), cmap, _mod, consolidate=consolidate_technology_classes
                    )
                    for dets in adapter.predict_batch(tile_imgs, conf=conf, iou=iou)
                ]
            batch_pred_fn = _predict_tile_batch

        def _predict_tile(tile_img: Any, _mod: str = pair_mod, _predict: Callable[[Any], list[Any]] = raw_pred_fn) -> list[Any]:
            return consolidate_detections_for_module_type(
                list(_predict(tile_img)),
                cmap,
                _mod,
                consolidate=consolidate_technology_classes,
            )

        pipeline = InferencePipeline(
            _predict_tile,
            InferenceConfig(
                mode=InferenceMode.ORTHOMOSAIC_ONLY,
                tile_width=tile_width,
                tile_height=tile_height,
                overlap_fraction=overlap,
                tile_batch_size=eff_tile_batch,
                conf_thresh=conf,
                iou_thresh=iou,
                class_agnostic_nms=class_agnostic_nms,
                force_grayscale=force_grayscale,
                thermal_contrast_normalization=thermal_contrast_normalization,
                thermal_contrast_method=thermal_contrast_method,
                thermal_contrast_tables_only=thermal_contrast_tables_only,
                hybrid_missed_defect_pipeline=hybrid_missed_defect_pipeline,
                pass2_conf_floor=pass2_conf_floor,
                pass2_min_delta_t_c=pass2_min_delta_t_c,
                reflectance_map_path=refl_path,
                module_type=pair_mod,
            ),
            batch_detector_fn=batch_pred_fn,
            multiband_profile=getattr(adapter, "multiband_profile", None) if adapter is not None else None,
        )
        job_id = uuid.uuid4().hex
        asset_res = pipeline.run_orthomosaic(tif_path)
        asset_payload = _asset_result_payload(site_idx, asset_res, class_entries, job_id)
        asset_payload["source_type"] = "orthomosaic"
        asset_id = store.register_asset(project_id, {
            "path": str(tif_path),
            "sha256": asset_res.sha256 or "",
            "kind": "raster" if asset_res.coordinate_space == "georeferenced" else "image",
            "width": asset_res.width,
            "height": asset_res.height,
            "crs": asset_res.crs,
            "transform": list(asset_res.transform) if asset_res.transform else None,
        })
        asset_payload["asset_id"] = asset_id

        req_record = {
            "mode": "orthomosaic_only",
            "module_type": pair_mod,
            "asset_path": str(tif_path),
            "reflectance_map_path": refl_path,
            "weights_path": resolved_weights_str or str(weights_path or ""),
            "conf": conf,
            "iou": iou,
            "tile_profile": f"{tile_width}x{tile_height}",
            "overlap": overlap,
            "class_agnostic_nms": class_agnostic_nms,
            "consolidate_technology_classes": consolidate_technology_classes,
            "hybrid_missed_defect_pipeline": hybrid_missed_defect_pipeline,
            "pass2_conf_floor": pass2_conf_floor,
            "pass2_min_delta_t_c": pass2_min_delta_t_c,
            "batch_reference_geojson": str(geojson_path) if geojson_path is not None else None,
            "exclude_hotspots_from_2x_weight": bool(exclude_hotspots_from_2x_weight),
        }
        run_id = store.create_run(project_id, "ortho_only", req_record)
        store.link_run_asset(run_id, asset_id, role="inference_input")
        store.create_job(job_id, project_id, run_id, "inference", req_record)

        det_count = len(asset_payload.get("detections") or [])
        result_doc: dict[str, Any] = {
            "mode": "orthomosaic_only",
            "module_type": pair_mod,
            "module_type_warning": module_type_warning(pair_mod),
            "asset_count": 1,
            "detection_count": det_count,
            "reflectance_map_path": refl_path,
            "assets": [asset_payload],
            "completed_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        store.persist_inference_result(job_id, result_doc)
        compacted_asset = {k: v for k, v in asset_payload.items() if k != "detections"}
        compacted_asset["detection_count"] = det_count
        if asset_res.status not in {"clean", "needs_review"}:
            err_msg = asset_res.error or f"Inference ended with {asset_res.status}"
            store.update_job(job_id, status="failed", phase="failed", error=err_msg, result={**result_doc, "detections_compacted": True, "assets": [compacted_asset]})
            failed_sites.append({"job_id": job_id, "run_id": run_id, "site_label": pair["site_label"], "status": asset_res.status, "error": err_msg})
            continue
        final_result = {**result_doc, "detections_compacted": True, "assets": [compacted_asset]}
        store.update_job(job_id, status="running", phase="geojson_compare", result=final_result)

        compare_report: dict[str, Any] = {}
        missed_added = 0
        already_matched = 0
        try:
            if auto_add_missed and geojson_path is not None:
                eff_geojson_path = (
                    _filter_geojson_to_raster_bounds(
                        geojson_path, tif_path, app_home / 'cache' / 'batch_detect', geojson_crs=geojson_crs
                    )
                    if pair.get('master_geojson') else geojson_path
                )
                compare_report = import_missed_issues_from_geojson(
                    _batch_in_progress=True,
                    store=store,
                    app_home=app_home,
                    job_id=job_id,
                    asset_path=str(tif_path),
                    reflectance_map_path=refl_path,
                    geojson_path=str(eff_geojson_path),
                    geojson_crs=geojson_crs,
                    match_same_class_only=match_same_class_only,
                    include_layout_features=include_layout_features,
                    replace_existing=False,
                    review_geojson_only=review_geojson_only,
                    reward_matched_positives=reward_matched_positives,
                    penalize_unmatched_false_positives=(False if match_same_class_only else penalize_unmatched_false_positives),
                    exclude_hotspots_from_2x_weight=exclude_hotspots_from_2x_weight,
                    refresh_detection_module_association=refresh_detection_module_association,
                )
                missed_added = int(compare_report.get("imported_missed_count") or 0)
                already_matched = int(compare_report.get("already_detected_skipped") or 0)
                # Accuracy feedback loop: keep this site's per-class score, drop bulky outcome rows from the job payload.
                _strict = compare_report.get("strict_detection_metrics")
                if isinstance(_strict, dict):
                    scored_sites.append({
                        "site_label": pair["site_label"], "tif_path": str(tif_path),
                        "geojson_path": str(geojson_path) if geojson_path is not None else None,
                        "metrics": dict(_strict),
                    })
                    _strict.pop("outcomes", None)
                try:
                    from .annotation import deduplicate_reviewed_feedback_keep_latest
                    deduplicate_reviewed_feedback_keep_latest(app_home / "reviewed_missed_issues" / project_id)
                    deduplicate_reviewed_feedback_keep_latest(app_home / "reviewed_confirmed_positives" / project_id)
                except Exception:
                    logging.getLogger(__name__).debug("Post-batch keep-latest feedback dedup skipped", exc_info=True)

        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            store.update_job(job_id, status="failed", phase="geojson_compare", error=error)
            failed_sites.append({"job_id": job_id, "run_id": run_id, "site_label": pair["site_label"],
                                 "status": "geojson_compare_failed", "error": str(exc)})
            continue

        site_zip_descriptor: dict[str, Any] | None = None
        try:
            site_zip_descriptor = export_batch_site(
                store, app_home, project_id, run_id, job_id, compacted_asset, pair["site_label"]
            )
            active_count = site_zip_descriptor["detection_count"]
            compacted_asset["detection_count"] = active_count
            final_result["image_detection_zip"] = site_zip_descriptor
            final_result["detection_count"] = final_result["persisted_detection_count"] = active_count
            final_result["batch_geojson_compare_summary"] = {
                "matched_count": already_matched, "imported_missed_count": missed_added,
            }
            store.update_job(job_id, status="completed", phase="completed", result=final_result)
        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            store.update_job(job_id, status="failed", phase="export", error=error)
            failed_sites.append({"job_id": job_id, "run_id": run_id, "site_label": pair["site_label"],
                                 "status": "export_failed", "error": str(exc)})
            continue

        total_detected += det_count
        total_matched_in_geojson += already_matched
        total_missed_added += missed_added
        site_results.append({
            "site_label": pair["site_label"],
            "job_id": job_id,
            "run_id": run_id,
            "module_type": pair_mod,
            "tif_path": str(tif_path),
            "geojson_path": str(geojson_path) if geojson_path is not None else None,
            "reflectance_map_path": refl_path,
            "model_detected_count": det_count,
            "already_detected_in_geojson": already_matched,
            "missed_issues_added": missed_added,
            "final_total_issues": active_count,
            "compare_report": compare_report,
            "export_zip": site_zip_descriptor,
        })

    if adapter is not None and hasattr(adapter, "close"):
        try:
            adapter.close()
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 707", exc_info=True)
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback at line 713", exc_info=True)
    feedback_summary: dict[str, Any] | None = None
    if scored_sites:
        try:
            from .batch_feedback import write_batch_feedback
            feedback_summary = write_batch_feedback(app_home, project_id, scored_sites)
        except Exception:
            logging.getLogger(__name__).warning("Batch accuracy feedback report could not be written.", exc_info=True)
    return {
        "batch_feedback": feedback_summary,
        "status": ("partial_error" if site_results else "failed") if failed_sites else "completed",
        "failed_sites": failed_sites,
        "failed_count": len(failed_sites),
        "source_root": discovery["source_root"],
        "sites_processed": len(site_results),
        "skipped_folders": discovery["skipped_folders"],
        "total_model_detected": total_detected,
        "total_matched_in_geojson": total_matched_in_geojson,
        "total_missed_issues_added": total_missed_added,
        "sites": site_results,
    }
