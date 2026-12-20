"""Batch folder orthomosaic detection + GeoJSON comparison and automatic missed-issue import."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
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
            and d.casefold() not in {".git", "__pycache__", "node_modules"}
            and not is_link_or_reparse_point(folder / d)
        ]
        tifs = sorted(
            (folder / fn for fn in files if Path(fn).suffix.casefold() in {".tif", ".tiff", ".btf"} and not is_link_or_reparse_point(folder / fn)),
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
                and d.casefold() not in {".git", "__pycache__", "node_modules"}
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
                    if Path(fn).suffix.casefold() in {".tif", ".tiff", ".btf"}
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

    enriched_pairs: list[dict[str, Any]] = []
    for pair in raw_pairs:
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
        from pyproj import CRS, Transformer
        from shapely.geometry import Polygon, shape
        from shapely.ops import transform as shp_transform
        from .dataset_builder import _geojson_crs
        from .missed_geojson_import import _first_sample_coord

        raw = _json.loads(geojson_path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict) or not isinstance(raw.get("features"), list):
            raise ValueError("Expected a GeoJSON feature collection")
        features = raw["features"]
        if not features:
            return geojson_path
        with rasterio.open(tif_path) as ds:
            if ds.crs is None:
                raise ValueError("The target raster has no CRS")
            raster_crs = CRS.from_user_input(ds.crs)
            raster_box = Polygon([ds.transform * xy for xy in (
                (0, 0), (ds.width, 0), (ds.width, ds.height), (0, ds.height)
            )])
            explicit_override = geojson_crs.strip() if isinstance(geojson_crs, str) and geojson_crs.strip() else None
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
            transformer = (
                Transformer.from_crs(input_crs, raster_crs, always_xy=True).transform
                if input_crs != raster_crs else None
            )
            kept = []
            for feat in features:
                geom = (feat or {}).get("geometry")
                if not geom:
                    continue
                try:
                    shp = shape(geom)
                    if transformer is not None:
                        shp = shp_transform(transformer, shp)
                    if shp.intersects(raster_box):
                        kept.append(feat)
                except Exception:
                    continue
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
    eff_tile_batch = max(1, min(64, int(tile_batch_size) if tile_batch_size is not None else resolve_vram_aware_batch_size(8, resolved_device)))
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

    for site_idx, pair in enumerate(pairs, start=1):
        tif_path = Path(pair["tif_path"])
        geojson_path = Path(pair["geojson_path"]) if pair.get("geojson_path") else None
        pair_mod = str(pair["module_type"])
        refl_path = pair.get("reflectance_map_path")

        if detector_fn is not None:
            raw_pred_fn = detector_fn
            batch_pred_fn = None
        else:
            assert adapter is not None
            raw_pred_fn = lambda tile_img: adapter.predict(tile_img, conf=conf, iou=iou)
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
                    penalize_unmatched_false_positives=penalize_unmatched_false_positives,
                    exclude_hotspots_from_2x_weight=exclude_hotspots_from_2x_weight,
                    refresh_detection_module_association=refresh_detection_module_association,
                )
                missed_added = int(compare_report.get("imported_missed_count") or 0)
                already_matched = int(compare_report.get("already_detected_skipped") or 0)

        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            store.update_job(job_id, status="failed", phase="geojson_compare", error=error)
            failed_sites.append({"job_id": job_id, "run_id": run_id, "site_label": pair["site_label"],
                                 "status": "geojson_compare_failed", "error": str(exc)})
            continue

        site_zip_descriptor: dict[str, Any] | None = None
        try:
            from .export import create_orthomosaic_detection_zip
            safe_s_base = re.sub(r"[^A-Za-z0-9._ -]+", "_", tif_path.stem).strip(" ._-")[:80] or "site_detections"
            exp_dir_b = app_home / "projects" / project_id / "exports"
            exp_dir_b.mkdir(parents=True, exist_ok=True)
            storage_name_b = f"{safe_s_base}_{job_id[:8]}_batch_detections.zip"
            arc_path_b = exp_dir_b / storage_name_b
            live_dets_b = store.list_detections(run_id, limit=-1, include_retired=False, include_excluded=False)
            zip_res_b = create_orthomosaic_detection_zip(
                [{**compacted_asset, "detections": live_dets_b}],
                output_path=arc_path_b,
                archive_root_name=safe_s_base,
                metadata={"job_id": job_id, "run_id": run_id, "project_id": project_id, "site_label": pair["site_label"]},
                class_map=cmap,
            )
            exp_id_b = store.register_export(
                project_id, "image_detection_zip", arc_path_b, run_id=run_id, job_id=job_id,
                sha256=zip_res_b["sha256"],
                metadata={"file_name": f"{safe_s_base}.zip", "detection_count": zip_res_b["detection_count"]},
            )
            site_zip_descriptor = {
                "export_id": exp_id_b,
                "file_name": f"{safe_s_base}.zip",
                "storage_name": storage_name_b,
                "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                "image_count": zip_res_b["image_count"],
                "annotated_image_count": zip_res_b["annotated_image_count"],
                "metadata_inventory_count": 1,
                "detection_count": zip_res_b["detection_count"],
                "omitted_image_count": 0,
                "sha256": zip_res_b["sha256"],
                "file_size_bytes": zip_res_b["file_size_bytes"],
            }
            compacted_asset["detection_count"] = len(live_dets_b)
            final_result["image_detection_zip"] = site_zip_descriptor
            final_result["detection_count"] = final_result["persisted_detection_count"] = len(live_dets_b)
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
            "final_total_issues": len(live_dets_b),
            "compare_report": compare_report,
            "export_zip": site_zip_descriptor,
        })

    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    return {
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
