"""Diff an external manual QC GeoJSON against active orthomosaic detections and import only missed issues."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty
import logging

import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Callable

import numpy as np
from pyproj import CRS
from shapely import make_valid
from shapely.geometry import Polygon, box, shape
from shapely.ops import unary_union
from .obb import _spatial_candidates, _spatial_index
from .detection_metrics import score_issue_detections

from .annotation import export_reviewed_missed_issues_batch, purge_reviewed_exports_for_asset
from .config import canonical_class_taxonomy
from .dataset_builder import _geojson_crs, _polygon_parts
from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .inference import _pixel_to_local_metres_matrix
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type, resolve_technology_class_consolidation
from .store import SQLiteStore


from .geojson_import_helpers import (
    MissedGeoJSONImportError as MissedGeoJSONImportError,
    _COMMON_CLASS_ALIASES as _COMMON_CLASS_ALIASES,
    _LAYOUT_SKIP_CLASS_NAMES as _LAYOUT_SKIP_CLASS_NAMES,
    _build_class_resolver as _build_class_resolver,
    _export_penalties as _export_penalties,
    _exterior_pixels as _exterior_pixels,
    _exterior_pixels_python as _exterior_pixels_python,
    _first_sample_coord as _first_sample_coord,
    _fit_valid_inbounds_obb as _fit_valid_inbounds_obb,
    _purge_auto_hard_negatives_for_asset as _purge_auto_hard_negatives_for_asset,
    _resolve_feature_class as _resolve_feature_class,
    _round_geojson_coords_recursive as _round_geojson_coords_recursive,
    _slug as _slug,
    _training_tile_obb_for_polygon as _training_tile_obb_for_polygon,
    compute_geojson_issues_sha256 as compute_geojson_issues_sha256,
)


def _extract_ortho_nodata_mask_stage(
    ortho_path: Path,
    width: int,
    height: int,
) -> tuple[Any, float, float]:
    """Build a downsampled valid-pixel/nodata mask for a GeoTIFF orthomosaic."""
    ortho_nodata_mask_2d = None
    ortho_mask_sx = 1.0
    ortho_mask_sy = 1.0
    if ortho_path.suffix.casefold() in {".tif", ".tiff", ".btf"}:
        try:
            import rasterio
            from rasterio.enums import Resampling
            with rasterio.open(ortho_path) as _mds:
                mw = min(int(_mds.width), 1024)
                mh = min(int(_mds.height), 1024)
                if mw >= 8 and mh >= 8:
                    mask_2d = (_mds.dataset_mask(out_shape=(mh, mw), resampling=Resampling.nearest) > 0)
                    if bool(np.all(mask_2d)) and int(_mds.count) >= 1:
                        band_idxs = list(range(1, min(int(_mds.count), 3) + 1))
                        ov_bands = _mds.read(indexes=band_idxs, out_shape=(len(band_idxs), mh, mw), resampling=Resampling.nearest)
                        if ov_bands.dtype == np.uint8:
                            is_black = np.all(ov_bands <= 1, axis=0)
                            is_white = np.all(ov_bands >= 254, axis=0)
                            for cand_bg in (is_black, is_white):
                                border_hits = (
                                    int(cand_bg[0, :].sum()) + int(cand_bg[-1, :].sum())
                                    + int(cand_bg[:, 0].sum()) + int(cand_bg[:, -1].sum())
                                )
                                if border_hits >= max(16, (mw + mh) // 5):
                                    visited = _exterior_pixels(cand_bg)
                                    if int(visited.sum()) < int(0.95 * mh * mw):
                                        mask_2d = mask_2d & (~visited)
                    ortho_nodata_mask_2d = mask_2d
                    ortho_mask_sx = float(mw) / float(width)
                    ortho_mask_sy = float(mh) / float(height)
        except Exception:
            ortho_nodata_mask_2d = None
    return ortho_nodata_mask_2d, ortho_mask_sx, ortho_mask_sy


def _export_diagnose_and_persist_missed_candidates_stage(
    *,
    missed_candidates: list[dict[str, Any]],
    exclude_hotspots_from_2x_weight: bool,
    ortho_path: Path,
    output_root: Path,
    app_home: Path,
    context: dict[str, Any],
    job_id: str,
    job: dict[str, Any] | None,
    source_asset: dict[str, Any],
    crs_text: str,
    width: int,
    height: int,
    taxonomy: dict[str, Any],
    norm_mod_type: str,
    req_consolidate: bool,
    id_scope: str,
    issues_sha256: str,
    reflectance_map_path: str | Path | None,
    existing_rows: list[dict[str, Any]],
    store: Any,
    comparing: bool,
    refresh_detection_module_association: Any,
) -> tuple[list[str], int, int, str]:
    """Export reviewed missed-issue crops, run diagnostics/radiometry, and persist missed issues."""
    imported_ids: list[str] = []
    sample_count = 0
    missed_hotspots_1x_count = 0
    eff_refl_path = ""
    if not missed_candidates:
        return imported_ids, sample_count, missed_hotspots_1x_count, eff_refl_path
    missed_2x_items = [
        c for c in missed_candidates
        if not (exclude_hotspots_from_2x_weight and str(c["class_entry"]["name"]) == "hotspot")
    ]
    missed_1x_hotspot_items = [
        {**c, "oversample_missed": False}
        for c in missed_candidates
        if (exclude_hotspots_from_2x_weight and str(c["class_entry"]["name"]) == "hotspot")
    ]
    missed_hotspots_1x_count = len(missed_1x_hotspot_items)
    batch_saved_2x = export_reviewed_missed_issues_batch(
        asset_path=ortho_path,
        items=missed_2x_items,
        output_root=output_root,
        project_id=context["project_id"],
        job_id=job_id,
        taxonomy=taxonomy,
        oversample_missed=True,
        module_type=norm_mod_type,
        consolidate_classes=req_consolidate,
        identity_scope=id_scope,
        issues_sha256=issues_sha256,
    ) if missed_2x_items else []
    tp_1x_root_for_hotspots = app_home / "reviewed_confirmed_positives" / context["project_id"]
    batch_saved_1x = export_reviewed_missed_issues_batch(
        asset_path=ortho_path,
        items=missed_1x_hotspot_items,
        output_root=tp_1x_root_for_hotspots,
        project_id=context["project_id"],
        job_id=job_id,
        taxonomy=taxonomy,
        oversample_missed=False,
        module_type=norm_mod_type,
        consolidate_classes=req_consolidate,
        identity_scope=id_scope,
        issues_sha256=issues_sha256,
    ) if missed_1x_hotspot_items else []
    batch_saved = [*batch_saved_2x, *batch_saved_1x]
    saved_by_ann = {rec["annotation_id"]: rec for rec in batch_saved}
    sample_count = int(batch_saved_2x[-1].get("sample_count", len(batch_saved_2x))) if batch_saved_2x else 0
    dataset_id_2x = store.register_dataset(
        context["project_id"],
        "Reviewed Missed Issues",
        output_root,
        taxonomy_profile=taxonomy["name"],
        summary={
            "kind": "reviewed_missed_issues",
            "training_only": True,
            "class_count": 41,
            "sample_count": sample_count,
            "taxonomy_hash": taxonomy["hash"],
        },
    ) if batch_saved_2x else None
    dataset_id_1x = store.register_dataset(
        context["project_id"],
        "Reviewed Confirmed Positives",
        tp_1x_root_for_hotspots,
        taxonomy_profile=taxonomy["name"],
        summary={
            "kind": "reviewed_confirmed_positives",
            "training_only": True,
            "class_count": 41,
            "sample_count": int(batch_saved_1x[-1].get("sample_count", len(batch_saved_1x))),
            "taxonomy_hash": taxonomy["hash"],
        },
    ) if batch_saved_1x else None
    dataset_id = dataset_id_2x or dataset_id_1x or ""
    full_job = store.get_job(job_id) or {}
    full_res = dict_or_empty(full_job.get("result"))
    reg_attempts = (
        ((full_res.get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
        or ((full_res.get("registration") or {}).get("registration_attempts"))
        or []
    )
    registered_frames = [
        row for row in reg_attempts
        if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
    ]
    local_raw_by_name: dict[str, Path] = {}
    raw_folder_cfg = str((full_job.get("request") or {}).get("raw_folder_path") or "").strip()
    if raw_folder_cfg:
        rf_path = Path(raw_folder_cfg).expanduser()
        if not is_link_or_reparse_point(rf_path) and rf_path.is_dir():
            _raw_seen = 0
            for _cur_r, _dirs_r, _files_r in os.walk(rf_path, topdown=True, followlinks=False):
                _cur_p = Path(_cur_r)
                _dirs_r[:] = [d for d in _dirs_r if not d.startswith(".") and not is_link_or_reparse_point(_cur_p / d)]
                for _fn_r in _files_r:
                    if Path(_fn_r).suffix.lower() not in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}:
                        continue
                    _rp = _cur_p / _fn_r
                    if is_regular_nonsymlink_file(_rp):
                        local_raw_by_name.setdefault(_fn_r.casefold(), _rp)
                        _raw_seen += 1
                        if _raw_seen >= 20000:
                            break
                if _raw_seen >= 20000:
                    break

    # Strictly measure temperatures ONLY from raw thermal images OR an explicitly provided Thermal Reflectance Map
    eff_refl_path = str(
        reflectance_map_path
        or (full_job.get("request") or {}).get("reflectance_map_path")
        or full_res.get("reflectance_map_path")
        or ""
    ).strip() or None
    refl_measured_list: list[dict[str, object]] = []
    if eff_refl_path:
        try:
            from .inference_paths import resolve_orthomosaic_or_zip_path
            from .radiometry import measure_reflectance_map_temperatures
            resolved_refl = resolve_orthomosaic_or_zip_path(eff_refl_path)
            refl_measured_list = measure_reflectance_map_temperatures(
                resolved_refl,
                [{"class_index": c["class_index"], "class_name": c["class_entry"]["name"], "polygon": c["polygon"]} for c in missed_candidates],
                ortho_transform=source_asset.get("transform"),
                ortho_crs=crs_text,
                ortho_width=width,
                ortho_height=height,
            )
        except Exception:
            logging.getLogger(__name__).debug("Reflectance temperature lookup skipped during GeoJSON import", exc_info=True)
            refl_measured_list = []

    # HR-63-BATCH-PERF: Open one shared window reader & precompute detection geometry once across all missed candidates.
    from contextlib import ExitStack as _DiagExitStack
    from .config import load_class_map as _load_diag_cmap
    from .missed_diagnostics import append_missed_diagnostic_logs_batch, diagnose_missed_issue
    from .tiling import make_tile_windows as _make_diag_windows

    _diag_req = (full_job.get("request") or {}) if isinstance(full_job.get("request"), dict) else {}
    _tp_str = str(_diag_req.get("tile_profile") or "1024x1024").lower()
    try:
        _d_tw, _d_th = (max(64, int(x)) for x in _tp_str.split("x", 1))
    except Exception:
        _d_tw, _d_th = 1024, 1024
    _d_ov = float(_diag_req.get("overlap") if _diag_req.get("overlap") is not None else 0.20)
    if _d_ov > 1.0:
        _d_ov /= 100.0
    _diag_windows = _make_diag_windows(width, height, overlap_fraction=_d_ov, tile_width=_d_tw, tile_height=_d_th) if (width > _d_tw or height > _d_th) else []
    _diag_model_entries: list[tuple[str, dict[str, Any], Polygon, tuple[float, float, float, float], float]] = []
    for _er in existing_rows:
        _er_id = str(_er.get("id") or "")
        if not _er_id or _er_id.startswith("man-"):
            continue
        _er_pts = ((_er.get("geometry") or {}).get("polygon") if isinstance(_er.get("geometry"), dict) else None) or _er.get("polygon")
        if isinstance(_er_pts, list) and len(_er_pts) >= 3:
            try:
                _erp = Polygon(_er_pts)
                if _erp.is_valid and _erp.area > 0:
                    _diag_model_entries.append((_er_id, _er, _erp, _erp.bounds, float(_erp.area)))
            except Exception:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/missed_geojson_import.py:1159", exc_info=True)
                continue
    _deferred_diag_logs: list[dict[str, Any]] = []
    _bulk_missed_db_items: list[dict[str, Any]] = []
    with _DiagExitStack() as _diag_stack:
        _diag_reader: tuple[Any, Any, Any] | None = None
        try:
            from .ingest import inspect_asset as _insp_diag
            from .inference import _open_asset_window_reader as _open_diag_rw
            _d_info = _insp_diag(ortho_path, calculate_hash=False)
            _d_rw, _d_vr = _diag_stack.enter_context(_open_diag_rw(ortho_path, _d_info))
            _diag_reader = (_d_info, _d_rw, _d_vr)
        except Exception:
            _diag_reader = None
        _diag_model_spatial = (
            _spatial_index([entry[2] for entry in _diag_model_entries])
            if _diag_model_entries
            else (None, {}, {}, None)
        )
        _shared_diag_ctx: dict[str, Any] = {
            "cmap": _load_diag_cmap(),
            "job": job,
            "windows": _diag_windows,
            "model_det_entries": _diag_model_entries,
            "model_det_spatial": _diag_model_spatial,
            "preopened_reader": _diag_reader,
            "deferred_logs": _deferred_diag_logs,
        }

        for cand_i, cand in enumerate(missed_candidates):
            ann_id = cand["annotation_id"]
            saved_rec = saved_by_ann.get(ann_id)
            if saved_rec is None:
                continue
            cls_entry = cand["class_entry"]
            c_props = cand.get("properties") or {}
            extra_meas: dict[str, Any] = {"imported_from_geojson": True, "model_matched": False, "geojson_match_state": "missed_by_model", "original_geojson_class": cand.get("original_geojson_class"), "consolidated_for_thermal": bool(cand.get("consolidated_for_thermal"))}
            for src_k, dst_k in (
                ("temperature_max", "t_max_c"), ("t_max_c", "t_max_c"), ("max_temp", "t_max_c"), ("max", "t_max_c"),
                ("temperature_min", "t_min_c"), ("t_min_c", "t_min_c"), ("min_temp", "t_min_c"), ("min", "t_min_c"),
                ("temperature_difference", "delta_t_c"), ("delta_t_c", "delta_t_c"), ("delta_temp", "delta_t_c"), ("delta", "delta_t_c"),
            ):
                val_t = c_props.get(src_k)
                if val_t is not None and dst_k not in extra_meas:
                    try:
                        fv = float(val_t)
                        if math.isfinite(fv):
                            extra_meas[dst_k] = fv
                    except (TypeError, ValueError):
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 974")

            near_paths_out: list[str] = []
            near_markers_out: list[dict[str, Any]] = []
            if registered_frames:
                try:
                    from .inference import project_ortho_box_to_nearest_raw_frames
                    p_paths, p_markers = project_ortho_box_to_nearest_raw_frames(cand["polygon"], registered_frames, top_k=4)
                    near_paths_out = list(p_paths)
                    near_markers_out = list(p_markers)
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 984", exc_info=True)
            if not near_markers_out and local_raw_by_name:
                from urllib.parse import unquote
                for att in list(c_props.get("attachments") or []) + list(c_props.get("raw_images") or []):
                    if not isinstance(att, dict):
                        continue
                    loc = att.get("location")
                    px_loc = [float(loc[0]), float(loc[1])] if (isinstance(loc, (list, tuple)) and len(loc) == 2 and (loc[0] or loc[1])) else None
                    if px_loc is None:
                        continue
                    raw_key = ""
                    if isinstance(att.get("service"), dict):
                        raw_key = str(att["service"].get("key") or "")
                    if not raw_key and att.get("src"):
                        raw_key = unquote(str(att["src"]))
                    bname = Path(raw_key.split("&")[0].replace("\\", "/")).name.casefold()
                    matched_local = local_raw_by_name.get(bname)
                    if matched_local is not None and str(matched_local) not in near_paths_out:
                        iw, ih = 640, 512
                        try:
                            from PIL import Image
                            with Image.open(matched_local) as im_chk:
                                iw, ih = im_chk.size
                        except Exception:
                            logging.getLogger(__name__).debug("Non-fatal fallback at line 1008", exc_info=True)
                        near_paths_out.append(str(matched_local))
                        near_markers_out.append({
                            "image_path": str(matched_local),
                            "image_name": matched_local.name,
                            "marker_px": px_loc,
                            "image_size": [iw, ih],
                            "inside_frame": True,
                        })
                        if len(near_markers_out) >= 4:
                            break
            if near_paths_out:
                extra_meas["nearest_raw_images"] = near_paths_out
            if near_markers_out:
                extra_meas["raw_image_markers"] = near_markers_out
            # Measure from raw thermal frames first when available; fall back to explicit Reflectance Map when provided
            if near_markers_out and "t_max_c" not in extra_meas:
                try:
                    from .radiometry import is_mechanical_zero_class, measure_raw_frame_temperatures, mechanical_zero_measurement, reconcile_multiframe_glare_temperatures
                    if is_mechanical_zero_class(cand["class_index"]):
                        extra_meas.update(mechanical_zero_measurement())
                    else:
                        raw_views_tm = []
                        for pm in near_markers_out[:2]:
                            if pm.get("inside_frame") and pm.get("image_path") and (pm.get("polygon_px") or pm.get("marker_px")):
                                poly_q = pm.get("polygon_px")
                                if not poly_q and pm.get("marker_px"):
                                    mx_p, my_p = float(pm["marker_px"][0]), float(pm["marker_px"][1])
                                    poly_q = [[mx_p - 8, my_p - 8], [mx_p + 8, my_p - 8], [mx_p + 8, my_p + 8], [mx_p - 8, my_p + 8]]
                                tm_r = measure_raw_frame_temperatures(pm["image_path"], [{"class_index": cand["class_index"], "polygon_px": poly_q}])
                                if tm_r and tm_r[0] and tm_r[0].get("t_max_c") is not None:
                                    raw_views_tm.append(tm_r[0])
                        if raw_views_tm:
                            extra_meas.update(reconcile_multiframe_glare_temperatures(raw_views_tm))
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 1043", exc_info=True)
            if cand_i < len(refl_measured_list) and refl_measured_list[cand_i]:
                for tk, tv in refl_measured_list[cand_i].items():
                    if tk not in extra_meas or extra_meas[tk] is None:
                        extra_meas[tk] = tv

            try:
                from .missed_diagnostics import diagnose_missed_issue
                extra_meas["missed_diagnosis"] = diagnose_missed_issue(
                    app_home=app_home,
                    store=store,
                    job_id=job_id,
                    detection_id=ann_id,
                    asset_path=ortho_path,
                    polygon=cand["polygon"],
                    class_index=int(cand["class_index"]),
                    class_name=str(cls_entry["name"]),
                    origin="geojson_imported",
                    near_markers=near_markers_out,
                    probe_model=False,
                )
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 1065", exc_info=True)

            _bulk_missed_db_items.append({
                "dataset_id": (dataset_id_1x if (exclude_hotspots_from_2x_weight and str(cls_entry["name"]) == "hotspot" and dataset_id_1x) else dataset_id),
                "annotation_id": ann_id,
                "model_index": int(cand["class_index"]),
                "class_id": int(cls_entry["class_id"]),
                "class_name": str(cls_entry["name"]),
                "class_display_name": str(cls_entry["display_name"]),
                "polygon": cand["polygon"],
                "coordinate_space": "georeferenced",
                "width": width,
                "height": height,
                "sample_image_path": saved_rec["image_path"],
                "sample_label_path": saved_rec["label_path"],
                "notes": cand["notes"],
                "review_status": "confirmed",
                "extra_measurement": extra_meas,
            })
            imported_ids.append(ann_id)
    if _deferred_diag_logs:
        append_missed_diagnostic_logs_batch(app_home, _deferred_diag_logs)
    if _bulk_missed_db_items:
        if hasattr(store, "record_reviewed_missed_issues_bulk"):
            store.record_reviewed_missed_issues_bulk(
                job_id=job_id,
                asset_id=context["asset_id"],
                items=_bulk_missed_db_items,
                _batch_in_progress=comparing,
            )
        else:
            for _it in _bulk_missed_db_items:
                store.record_reviewed_missed_issue(_batch_in_progress=comparing, job_id=job_id, asset_id=context["asset_id"], **_it)
        if callable(refresh_detection_module_association):
            for _aid in imported_ids:
                try:
                    refresh_detection_module_association(job_id, _aid)
                except Exception:
                    logging.getLogger(__name__).debug("Module association refresh skipped for %s", _aid, exc_info=True)
    return imported_ids, sample_count, missed_hotspots_1x_count, str(eff_refl_path or "")


def _persist_review_geojson_only_matches_stage(
    *,
    matched_geojson_review_items: list[dict[str, Any]],
    existing_rows: list[dict[str, Any]],
    ortho_path: Path,
    app_home: Path,
    context: dict[str, Any],
    job_id: str,
    source_asset: dict[str, Any],
    crs_text: str,
    width: int,
    height: int,
    taxonomy: dict[str, Any],
    norm_mod_type: str,
    req_consolidate: bool,
    id_scope: str,
    issues_sha256: str,
    reflectance_map_path: str | Path | None,
    store: Any,
    comparing: bool,
) -> tuple[list[str], int]:
    """Persist matched GeoJSON features as confirmed positives and retire raw model predictions in review-only mode."""
    matched_geojson_imported_ids: list[str] = []
    retired_raw_model_count = 0
    # Persist matched GeoJSON features onto the review canvas (tagged Detected by Model + exported 1.0x to reviewed_confirmed_positives)
    if matched_geojson_review_items:
        tp_geo_root = app_home / "reviewed_confirmed_positives" / context["project_id"]
        tp_geo_saved = export_reviewed_missed_issues_batch(
            asset_path=ortho_path,
            items=matched_geojson_review_items,
            output_root=tp_geo_root,
            project_id=context["project_id"],
            job_id=job_id,
            taxonomy=taxonomy,
            oversample_missed=False,
            module_type=norm_mod_type,
            consolidate_classes=req_consolidate,
            identity_scope=id_scope,
        issues_sha256=issues_sha256,
        )
        tp_saved_map = {rec["annotation_id"]: rec for rec in tp_geo_saved}
        tp_ds_id = store.register_dataset(
            context["project_id"],
            "Reviewed Confirmed Positives",
            tp_geo_root,
            taxonomy_profile=taxonomy["name"],
            summary={
                "kind": "reviewed_confirmed_positives",
                "training_only": True,
                "class_count": 41,
                "sample_count": int(tp_geo_saved[-1].get("sample_count", len(tp_geo_saved))) if tp_geo_saved else 0,
                "taxonomy_hash": taxonomy["hash"],
            },
        )
        _bulk_matched_tp_items: list[dict[str, Any]] = []
        for m_item in matched_geojson_review_items:
            m_ann_id = m_item["annotation_id"]
            m_saved = tp_saved_map.get(m_ann_id)
            if m_saved is None:
                continue
            m_cls_entry = m_item["class_entry"]
            m_row_prev = m_item.get("matched_model_row") or {}
            m_meas: dict[str, Any] = {
                "imported_from_geojson": True,
                "model_matched": True,
                "geojson_match_state": "detected_by_model",
                "matched_model_confidence": m_item.get("matched_model_confidence"),
                "matched_model_class": m_item.get("matched_model_class"),
                "original_geojson_class": m_item.get("original_geojson_class"),
                "consolidated_for_thermal": bool(m_item.get("consolidated_for_thermal")),
            }
            for tk_inh in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality", "nearest_raw_images", "raw_image_markers"):
                if m_row_prev.get(tk_inh) is not None:
                    m_meas[tk_inh] = m_row_prev[tk_inh]
            for src_k, dst_k in (
                ("temperature_max", "t_max_c"), ("t_max_c", "t_max_c"), ("max_temp", "t_max_c"),
                ("temperature_min", "t_min_c"), ("t_min_c", "t_min_c"), ("min_temp", "t_min_c"),
                ("temperature_difference", "delta_t_c"), ("delta_t_c", "delta_t_c"), ("delta_temp", "delta_t_c"),
            ):
                vt = (m_item.get("properties") or {}).get(src_k)
                if vt is not None and dst_k not in m_meas:
                    try:
                        fv = float(vt)
                        if math.isfinite(fv):
                            m_meas[dst_k] = fv
                    except (TypeError, ValueError):
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1157")
            if "t_max_c" not in m_meas:
                try:
                    m_job_doc = store.get_job(job_id) or {}
                    m_res_doc = dict_or_empty(m_job_doc.get("result"))
                    m_refl = str(reflectance_map_path or (m_job_doc.get("request") or {}).get("reflectance_map_path") or m_res_doc.get("reflectance_map_path") or "").strip()
                    if m_refl:
                        from .inference_paths import resolve_orthomosaic_or_zip_path
                        from .radiometry import measure_reflectance_map_temperatures
                        tm_m = measure_reflectance_map_temperatures(
                            resolve_orthomosaic_or_zip_path(m_refl),
                            [{"class_index": m_item["class_index"], "class_name": m_cls_entry["name"], "polygon": m_item["polygon"]}],
                            ortho_transform=source_asset.get("transform"),
                            ortho_crs=crs_text,
                            ortho_width=width,
                            ortho_height=height,
                        )
                        if tm_m and tm_m[0]:
                            m_meas.update(tm_m[0])
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 1176", exc_info=True)
            _bulk_matched_tp_items.append({
                "dataset_id": tp_ds_id,
                "annotation_id": m_ann_id,
                "model_index": int(m_item["class_index"]),
                "class_id": int(m_cls_entry["class_id"]),
                "class_name": str(m_cls_entry["name"]),
                "class_display_name": str(m_cls_entry["display_name"]),
                "polygon": m_item["polygon"],
                "coordinate_space": "georeferenced",
                "width": width,
                "height": height,
                "sample_image_path": m_saved["image_path"],
                "sample_label_path": m_saved["label_path"],
                "notes": m_item["notes"],
                "review_status": "confirmed",
                "extra_measurement": m_meas,
            })
            matched_geojson_imported_ids.append(m_ann_id)
        if _bulk_matched_tp_items:
            if hasattr(store, "record_reviewed_missed_issues_bulk"):
                store.record_reviewed_missed_issues_bulk(
                    job_id=job_id,
                    asset_id=context["asset_id"],
                    items=_bulk_matched_tp_items,
                    _batch_in_progress=comparing,
                )
            else:
                for _mit in _bulk_matched_tp_items:
                    store.record_reviewed_missed_issue(_batch_in_progress=comparing, job_id=job_id, asset_id=context["asset_id"], **_mit)
    # Retire raw model predictions from this Batch review canvas in ONE bulk SQLite transaction!
    _raw_ids_to_retire = [
        str(ex_row.get("id") or "")
        for ex_row in existing_rows
        if str(ex_row.get("id") or "") and not str(ex_row.get("id") or "").startswith("man-")
    ]
    if _raw_ids_to_retire:
        if hasattr(store, "retire_detections_bulk"):
            retired_raw_model_count += store.retire_detections_bulk(
                job_id, _raw_ids_to_retire, _batch_in_progress=comparing
            )
        else:
            for _ex_id in _raw_ids_to_retire:
                store.retire_detection(job_id, _ex_id, _batch_in_progress=comparing)
                retired_raw_model_count += 1
    return matched_geojson_imported_ids, retired_raw_model_count


def _grade_tps_and_penalize_fps_stage(
    *,
    review_geojson_only: bool,
    reward_matched_positives: bool,
    penalize_unmatched_false_positives: bool,
    matched_geojson_imported_ids: list[str],
    matched_existing_indices: set[int],
    nested_in_string_existing_indices: set[int],
    existing_det_rows: list[dict[str, Any]],
    by_index: dict[int, dict[str, Any]],
    source_label: str,
    job_id: str,
    run_id: str,
    id_scope: str,
    ortho_path: Path,
    width: int,
    height: int,
    app_home: Path,
    context: dict[str, Any],
    taxonomy: dict[str, Any],
    norm_mod_type: str,
    req_consolidate: bool,
    issues_sha256: str,
    store: Any,
) -> tuple[int, int]:
    """Auto-grade verified true positives (1.0x) and export unmatched false positives (2.0x hard negatives)."""
    confirmed_true_positive_count = 0
    penalized_false_positive_count = 0
    if review_geojson_only:
        confirmed_true_positive_count = len(matched_geojson_imported_ids)
    elif reward_matched_positives and matched_existing_indices:
        tp_export_items: list[dict[str, Any]] = []
        for m_idx in sorted(matched_existing_indices):
            m_row = existing_det_rows[m_idx]
            m_id = str(m_row.get("id") or "")
            if not m_id:
                continue
            cur_st = str(m_row.get("review_status") or "needs_review")
            old_note = str(m_row.get("notes") or "").strip()
            tp_tag = f"[Verified True Positive vs {source_label}]"
            new_note = (f"{old_note} {tp_tag}".strip() if tp_tag not in old_note else old_note)[:1000]
            try:
                if cur_st != "confirmed" or tp_tag not in old_note:
                    store.review_detection(m_id, {"status": "confirmed", "notes": new_note})
                confirmed_true_positive_count += 1
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 1241", exc_info=True)
            if not m_id.startswith("man-"):
                m_pts = (m_row.get("geometry") or {}).get("polygon") or []
                m_cls = int(m_row.get("model_index", m_row.get("class_index", 0)))
                if len(m_pts) == 4 and m_cls in by_index:
                    tp_hash = hashlib.sha256(f"{job_id}|{id_scope}|{ortho_path}|{m_id}".encode("utf-8")).hexdigest()[:16]
                    tp_export_items.append({
                        "annotation_id": f"tp-geo-{tp_hash}",
                        "class_index": m_cls,
                        "class_entry": by_index[m_cls],
                        "polygon": [[float(p[0]), float(p[1])] for p in m_pts],
                        "training_polygon": _training_tile_obb_for_polygon([(float(p[0]), float(p[1])) for p in m_pts], width, height),
                        "oversample_missed": False,
                    })
        if tp_export_items:
            try:
                tp_output_root = app_home / "reviewed_confirmed_positives" / context["project_id"]
                tp_saved = export_reviewed_missed_issues_batch(
                    asset_path=ortho_path,
                    items=tp_export_items,
                    output_root=tp_output_root,
                    project_id=context["project_id"],
                    job_id=job_id,
                    taxonomy=taxonomy,
                    oversample_missed=False,
                    module_type=norm_mod_type,
                    consolidate_classes=req_consolidate,
                    identity_scope=id_scope,
            issues_sha256=issues_sha256,
                )
                if tp_saved:
                    tp_sample_count = int(tp_saved[-1].get("sample_count", len(tp_saved)))
                    store.register_dataset(
                        context["project_id"],
                        "Reviewed Confirmed Positives",
                        tp_output_root,
                        taxonomy_profile=taxonomy["name"],
                        summary={
                            "kind": "reviewed_confirmed_positives",
                            "training_only": True,
                            "class_count": 41,
                            "sample_count": tp_sample_count,
                            "taxonomy_hash": taxonomy["hash"],
                        },
                    )
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 1285", exc_info=True)

    if penalize_unmatched_false_positives and (not review_geojson_only) and existing_det_rows:
        fp_ids_to_export: list[str] = []
        for idx_e, e_row in enumerate(existing_det_rows):
            if idx_e in matched_existing_indices or idx_e in nested_in_string_existing_indices:
                continue
            e_id = str(e_row.get("id") or "")
            if not e_id or e_id.startswith("man-") or bool(e_row.get("manual")):
                continue
            store.review_detection(
                e_id,
                {"status": "rejected", "notes": f"[Unmatched false positive vs {source_label} — 2.0x hard negative]"},
            )
            store.set_detection_excluded(e_id, True)
            fp_ids_to_export.append(e_id)
        if fp_ids_to_export:
            penalized_false_positive_count = _export_penalties(
                store, run_id, job_id, fp_ids_to_export, app_home, norm_mod_type
            )
    return confirmed_true_positive_count, penalized_false_positive_count


def _compute_yoloe_recovery_metrics_stage(
    scoring_refs: list[tuple[Any, int]],
    existing_polys: list[Any],
    existing_classes: list[int],
    existing_det_rows: list[dict[str, Any]],
    *,
    match_same_class: bool,
) -> dict[str, Any] | None:
    """Priority 6: Compute YOLOE-26 Recovery Recall & genuine/FP rates when ground truth is compared."""
    from .yoloe_pass2 import evaluate_yoloe_recovery_metrics

    pass1_tuples: list[tuple[Any, int, str]] = []
    yoloe_tuples: list[tuple[Any, int, str]] = []
    for poly, cls_i, row in zip(existing_polys, existing_classes, existing_det_rows):
        src_tag = str(row.get("detection_source") or (row.get("measurement") or {}).get("detection_source") or "").strip().casefold()
        c_name = str(row.get("class_name") or f"class_{cls_i}")
        if src_tag == "yoloe_pass2":
            yoloe_tuples.append((poly, int(cls_i), c_name))
        else:
            pass1_tuples.append((poly, int(cls_i), c_name))
    if not yoloe_tuples:
        return None
    gt_tuples = [(poly, int(cls_i), f"class_{cls_i}") for poly, cls_i in scoring_refs]
    return evaluate_yoloe_recovery_metrics(
        pass1_tuples,
        yoloe_tuples,
        gt_tuples,
        match_same_class=bool(match_same_class),
    )


def import_missed_issues_from_geojson(
    *,
    store: SQLiteStore,
    app_home: Path,
    job_id: str,
    asset_path: str | None = None,
    reflectance_map_path: str | None = None,
    geojson_path: str | None = None,
    geojson_data: dict[str, Any] | None = None,
    geojson_crs: str | None = None,
    default_class_index: int | None = None,
    use_default_class_for_unclassified: bool = False,
    match_same_class_only: bool = False,
    include_layout_features: bool = False,
    replace_existing: bool = False,
    review_geojson_only: bool = False,
    reward_matched_positives: bool = True,
    penalize_unmatched_false_positives: bool = False,
    exclude_hotspots_from_2x_weight: bool = True,
    _batch_in_progress: bool = False,
    overlap_iou_threshold: float = 0.20,
    containment_threshold: float = 0.45,
    min_area_px: float = 4.0,
    refresh_detection_module_association: Callable[[str, str], Any] | None = None,
    stage_predictions: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Compare an external manual GeoJSON against active detections on an orthomosaic and import only missed issues."""
    from .geo import coerce_affine as _coerce_affine

    # HR-60-SAME-CLS: Never auto-penalize unmatched YOLO boxes as 2.0x hard negatives when strict same-class matching is on.
    if match_same_class_only:
        penalize_unmatched_false_positives = False

    job = store.get_job_summary(job_id)
    comparing = bool(_batch_in_progress and job and job.get("status") == "running"
                     and job.get("phase") == "geojson_compare")
    replace_asset_feedback = bool(_batch_in_progress or replace_existing)
    id_scope = "asset_latest" if replace_asset_feedback else str(job_id)
    if not job or job.get("kind") != "inference" or not job.get("run_id") or (
        job.get("status") != "completed" and not comparing
    ):
        raise MissedGeoJSONImportError("Select a completed orthomosaic inference run before importing missed issues.")
    run_id = str(job["run_id"])
    result = job.get("result") or {}
    assets = [a for a in (result.get("assets") or []) if isinstance(a, dict)]

    source_asset: dict[str, Any] | None = None
    if asset_path and str(asset_path).strip():
        target = Path(str(asset_path)).expanduser().resolve(strict=True)
        for item in assets:
            try:
                if Path(str(item.get("asset_path") or "")).expanduser().resolve(strict=True) == target:
                    source_asset = item
                    break
            except (OSError, RuntimeError):
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/missed_geojson_import.py:519", exc_info=True)
                continue
        if source_asset is None:
            raise MissedGeoJSONImportError("The selected orthomosaic does not belong to this inference run.")
    else:
        source_asset = next((item for item in assets if item.get("coordinate_space") == "georeferenced"), None)
    if source_asset is None:
        raise MissedGeoJSONImportError("This inference run has no georeferenced orthomosaic asset to align GeoJSON coordinates against.")
    if source_asset.get("coordinate_space") != "georeferenced" or not source_asset.get("crs") or not source_asset.get("transform"):
        raise MissedGeoJSONImportError("GeoJSON missed-issue import requires a georeferenced orthomosaic with a valid CRS and affine transform.")

    ortho_path = Path(str(source_asset["asset_path"])).expanduser().resolve(strict=True)
    width = int(source_asset.get("width") or 0)
    height = int(source_asset.get("height") or 0)
    if width < 1 or height < 1:
        raise MissedGeoJSONImportError("Orthomosaic pixel dimensions are unavailable.")

    if geojson_data is not None:
        doc = geojson_data
        source_label = "uploaded GeoJSON"
    elif geojson_path and str(geojson_path).strip():
        gpath = Path(str(geojson_path)).expanduser()
        if is_link_or_reparse_point(gpath):
            raise MissedGeoJSONImportError("GeoJSON path cannot be a symbolic link or reparse point.")
        resolved_gpath = gpath.resolve(strict=True)
        if not is_regular_nonsymlink_file(resolved_gpath):
            raise MissedGeoJSONImportError(f"GeoJSON file was not found: {geojson_path}")
        if resolved_gpath.stat().st_size > 128 * 1024 * 1024:
            raise MissedGeoJSONImportError("GeoJSON file exceeds the 128 MiB safety limit.")
        try:
            doc = json.loads(resolved_gpath.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MissedGeoJSONImportError(f"Could not parse GeoJSON file: {exc}") from exc
        source_label = resolved_gpath.name
    else:
        raise MissedGeoJSONImportError("Pick a .geojson / .json file or enter a GeoJSON path first.")

    if not isinstance(doc, dict) or not isinstance(doc.get("features"), list):
        raise MissedGeoJSONImportError("GeoJSON must be a FeatureCollection containing a 'features' list.")
    features = doc["features"]
    if not features and not _batch_in_progress:
        raise MissedGeoJSONImportError("The supplied GeoJSON contains 0 features.")
    issues_sha256 = compute_geojson_issues_sha256(geojson_data=doc)
    if replace_asset_feedback and issues_sha256:
        id_scope = f"issues_{issues_sha256[:16]}"
    if len(features) > 100000:
        raise MissedGeoJSONImportError("GeoJSON exceeds the 100,000-feature safety limit.")

    crs_text = source_asset.get("crs_wkt") or source_asset.get("crs")
    raster_crs = CRS.from_user_input(crs_text)
    explicit_override = geojson_crs.strip() if isinstance(geojson_crs, str) and geojson_crs.strip() else None
    sample_xy = _first_sample_coord(features)
    if explicit_override:
        try:
            input_crs = CRS.from_user_input(explicit_override)
        except Exception as exc:
            raise MissedGeoJSONImportError(f"Invalid GeoJSON CRS override {explicit_override!r}: {exc}") from exc
    elif sample_xy is not None and (abs(sample_xy[0]) > 180.0 or abs(sample_xy[1]) > 90.0) and raster_crs.is_projected:
        try:
            declared_cand = _geojson_crs(doc, None)
            input_crs = raster_crs if declared_cand.is_geographic else declared_cand
        except Exception:
            input_crs = raster_crs
    else:
        try:
            input_crs = _geojson_crs(doc, None)
        except Exception:
            input_crs = CRS.from_epsg(4326)

    from .geo import create_accurate_transformer as _create_accurate_transformer

    source_transform = _coerce_affine(source_asset["transform"][:6])
    inverse_transform = ~source_transform
    transformer = _create_accurate_transformer(input_crs, raster_crs)

    raw_mod_type = (job.get("request") or {}).get("module_type") or result.get("module_type") or "other"
    try:
        norm_mod_type = normalize_module_type(str(raw_mod_type), allow_mixed=True)
    except ValueError:
        norm_mod_type = "other"
    excluded_class_names = (
        MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mod_type, frozenset())
        if norm_mod_type in {"crystalline_silicon", "thin_film"}
        else frozenset()
    )

    by_index, by_id, by_slug = _build_class_resolver()

    cleared_before_import = 0
    if replace_existing:
        cleared_res = store.clear_all_detections(job_id, asset_path=str(ortho_path))
        cleared_before_import = int(cleared_res.get("cleared_count") or 0)
        proj_for_clear = str(job.get("project_id") or "")
        if proj_for_clear:
            from .annotation import delete_reviewed_exports_bulk, remove_confirmed_positive_feedback_bulk
            cleared_ids = [str(cid) for cid in (cleared_res.get("cleared_ids") or []) if str(cid or "").strip()]
            if cleared_ids:
                tp_clear_root = app_home / "reviewed_confirmed_positives" / proj_for_clear
                missed_clear_root = app_home / "reviewed_missed_issues" / proj_for_clear
                delete_reviewed_exports_bulk(output_root=missed_clear_root, annotation_ids=cleared_ids)
                delete_reviewed_exports_bulk(output_root=tp_clear_root, annotation_ids=cleared_ids)
                remove_confirmed_positive_feedback_bulk(
                    tp_clear_root, job_id=job_id, detection_ids=cleared_ids, asset_path=ortho_path
                )

    # Load all active non-rejected existing detections on this orthomosaic
    existing_rows: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    while True:
        page = store.list_detections_page(
            run_id, limit=2000, cursor=cursor,
            include_retired=False, include_excluded=False,
            asset_path=str(ortho_path),
        )
        for item in page.get("items") or []:
            if str(item.get("review_status") or "") == "rejected":
                continue
            existing_rows.append(item)
        if not page.get("has_more") or not page.get("next_cursor") or page["next_cursor"] in seen_cursors:
            break
        seen_cursors.add(str(page["next_cursor"]))
        cursor = str(page["next_cursor"])

    px_to_m = _pixel_to_local_metres_matrix(source_asset["transform"], crs_text, width, height)

    def _to_comparison_poly(pts_px: list[list[float]] | tuple[tuple[float, float], ...]) -> Polygon | None:
        arr = np.asarray(pts_px, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != 2 or len(arr) < 3 or not np.isfinite(arr).all():
            return None
        mapped = (arr @ px_to_m.T) if px_to_m is not None else arr
        poly = Polygon(mapped)
        if not poly.is_valid:
            poly = poly.buffer(0)
        return poly if (not poly.is_empty and poly.area > 1e-9) else None

    from .obb import SPANNING_STRING_CLASS_INDICES, SUB_STRING_THERMAL_CLASS_INDICES

    from .module_types import consolidate_class_index_for_technology
    scoring_consolidated = bool((job.get("request") or {}).get("consolidate_technology_classes", True))
    existing_polys: list[Polygon] = []
    existing_classes: list[int] = []
    existing_det_rows: list[dict[str, Any]] = []
    for item in existing_rows:
        geom_pts = (item.get("geometry") or {}).get("polygon") or []
        c_idx = int(item.get("model_index", item.get("class_index", 0)))
        if by_index.get(c_idx, {}).get("name") in _LAYOUT_SKIP_CLASS_NAMES:
            continue
        epoly = _to_comparison_poly(geom_pts)
        if epoly is not None:
            existing_polys.append(epoly)
            existing_classes.append(consolidate_class_index_for_technology(c_idx, norm_mod_type, consolidate=scoring_consolidated))
            existing_det_rows.append(item)

    matched_existing_indices: set[int] = set()
    nested_in_string_existing_indices: set[int] = set()
    matched_geojson_review_items: list[dict[str, Any]] = []

    ex_tree, ex_id_map, ex_wkb_map, ex_tree_indices = _spatial_index(existing_polys)

    skipped_layout = 0
    skipped_excluded_or_rejected = 0
    skipped_unclassified = 0
    skipped_inapplicable_tech = 0
    skipped_non_polygon = 0
    skipped_outside_or_invalid = 0
    skipped_already_detected = 0
    skipped_duplicate_in_geojson = 0

    ortho_nodata_mask_2d, ortho_mask_sx, ortho_mask_sy = _extract_ortho_nodata_mask_stage(
        ortho_path, width, height
    )

    missed_candidates: list[dict[str, Any]] = []
    imported_comp_polys: list[tuple[Polygon, int]] = []
    scoring_refs: list[tuple[Polygon, int]] = []
    scoring_seen: set[tuple[int, bytes]] = set()

    for _feat_no, feature in enumerate(features, start=1):
        if not isinstance(feature, dict):
            skipped_outside_or_invalid += 1
            continue
        props = dict_or_empty(feature.get("properties"))
        if props.get("excluded") is True or str(props.get("excluded") or "").strip().casefold() == "true":
            skipped_excluded_or_rejected += 1
            continue
        if str(props.get("review_status") or props.get("status") or "").strip().casefold() == "rejected":
            skipped_excluded_or_rejected += 1
            continue
        cls_entry, skip_reason = _resolve_feature_class(
            props, by_index, by_id, by_slug,
            default_class_index=default_class_index,
            use_default_for_unclassified=use_default_class_for_unclassified,
            include_layout_features=include_layout_features,
        )
        if cls_entry is None:
            if skip_reason == "layout":
                skipped_layout += 1
            else:
                skipped_unclassified += 1
            continue
        if cls_entry["name"] in excluded_class_names:
            skipped_inapplicable_tech += 1
            continue
        original_geojson_class_name = str(cls_entry["name"])
        was_consolidated_for_thermal = False
        req_consolidate = bool((job.get("request") or {}).get("consolidate_technology_classes", True))
        if req_consolidate and norm_mod_type in {"crystalline_silicon", "thin_film"}:
            c_target, c_sources = resolve_technology_class_consolidation(norm_mod_type)
            if c_target and cls_entry["name"] in c_sources and c_target in by_slug:
                cls_entry = by_slug[c_target]
                was_consolidated_for_thermal = (str(cls_entry["name"]) != original_geojson_class_name)

        geom_json = feature.get("geometry")
        if not isinstance(geom_json, dict) or geom_json.get("type") not in ("Polygon", "MultiPolygon"):
            skipped_non_polygon += 1
            continue

        try:
            geom = shape(geom_json)
            if not geom.is_valid:
                geom = make_valid(geom)
            parts = _polygon_parts(geom)
        except Exception:
            skipped_outside_or_invalid += 1
            continue
        if not parts:
            skipped_outside_or_invalid += 1
            continue

        cls_idx = int(cls_entry["model_index"])
        raw_notes = str(props.get("notes") or props.get("comment") or props.get("description") or "").strip()
        missed_prefix = "[Missed by Model] " if review_geojson_only else ""
        note_text = (missed_prefix + raw_notes[:915] + f" [GeoJSON: {source_label}]") if raw_notes else f"{missed_prefix}Imported missed issue from {source_label}"

        for part in parts:
            try:
                def _ring_to_px(coords_seq: Any) -> list[tuple[float, float]] | None:
                    r_xy = [(float(pt[0]), float(pt[1])) for pt in coords_seq]
                    if input_crs != raster_crs:
                        r_xs, r_ys = transformer.transform([p[0] for p in r_xy], [p[1] for p in r_xy], errcheck=True)
                    else:
                        r_xs, r_ys = [p[0] for p in r_xy], [p[1] for p in r_xy]
                    r_px = [(inverse_transform @ (float(x), float(y)) if hasattr(inverse_transform, '__matmul__') else inverse_transform * (float(x), float(y))) for x, y in zip(r_xs, r_ys)]
                    if not r_px or not all(math.isfinite(x) and math.isfinite(y) for x, y in r_px):
                        return None
                    return r_px

                px_ring = _ring_to_px(part.exterior.coords)
                if px_ring is None:
                    skipped_outside_or_invalid += 1
                    continue
                px_holes: list[list[tuple[float, float]]] = []
                for interior in part.interiors:
                    h_px = _ring_to_px(interior.coords)
                    if h_px is not None and len(h_px) >= 4:
                        px_holes.append(h_px)
                px_poly = Polygon(px_ring, px_holes)
                if not px_poly.is_valid:
                    px_poly = make_valid(px_poly)
            except Exception:
                skipped_outside_or_invalid += 1
                continue

            sub_parts = _polygon_parts(px_poly)
            if not sub_parts:
                skipped_outside_or_invalid += 1
                continue
            raster_box_px = box(0.0, 0.0, float(width), float(height))
            for sub in sub_parts:
                if sub.area < float(min_area_px):
                    skipped_outside_or_invalid += 1
                    continue
                in_area = float(sub.intersection(raster_box_px).area)
                if in_area < float(min_area_px) or (sub.area > 16.0 and (in_area / float(sub.area)) < 0.25):
                    skipped_outside_or_invalid += 1
                    continue
                obb_pts = _fit_valid_inbounds_obb(sub, 0.0, 0.0, float(width), float(height), width, height)
                if obb_pts is None:
                    skipped_outside_or_invalid += 1
                    continue
                if ortho_nodata_mask_2d is not None:
                    mh_arr, mw_arr = ortho_nodata_mask_2d.shape
                    oxs = [pt[0] * ortho_mask_sx for pt in obb_pts]
                    oys = [pt[1] * ortho_mask_sy for pt in obb_pts]
                    mx0 = max(0, min(mw_arr - 1, int(math.floor(min(oxs)))))
                    mx1 = max(mx0 + 1, min(mw_arr, int(math.ceil(max(oxs)))))
                    my0 = max(0, min(mh_arr - 1, int(math.floor(min(oys)))))
                    my1 = max(my0 + 1, min(mh_arr, int(math.ceil(max(oys)))))
                    sub_valid = ortho_nodata_mask_2d[my0:my1, mx0:mx1]
                    if sub_valid.size > 0 and float(np.mean(sub_valid)) < 0.25:
                        skipped_outside_or_invalid += 1
                        continue
                comp_poly = _to_comparison_poly(obb_pts)
                if comp_poly is None:
                    skipped_outside_or_invalid += 1
                    continue

                # Count eligible reference issues independently of review containment,
                # class relaxation, union coverage and the feedback export policy.
                ref_key = (cls_idx, comp_poly.normalize().wkb)
                if ref_key not in scoring_seen:
                    scoring_refs.append((comp_poly, cls_idx))
                    scoring_seen.add(ref_key)

                # 1. Check against active existing detections on this orthomosaic
                already_hit = False
                overlapping_existing: list[tuple[int, Polygon]] = []
                if ex_tree is not None:
                    cand_hits = _spatial_candidates(
                        ex_tree, ex_id_map, ex_wkb_map, ex_tree_indices, comp_poly, len(existing_polys)
                    )
                    area_m = float(comp_poly.area)
                    for e_idx in sorted(cand_hits):
                        if e_idx < 0 or e_idx >= len(existing_polys):
                            continue
                        epoly = existing_polys[e_idx]
                        if not comp_poly.intersects(epoly):
                            continue
                        inter = float(comp_poly.intersection(epoly).area)
                        if inter <= 0.0:
                            continue
                        area_e = float(epoly.area)
                        ex_cls = existing_classes[e_idx]
                        if (
                            cls_idx in SPANNING_STRING_CLASS_INDICES
                            and ex_cls in SUB_STRING_THERMAL_CLASS_INDICES
                            and area_m >= 1.35 * area_e
                            and (inter / max(1e-12, area_e)) >= 0.65
                        ):
                            nested_in_string_existing_indices.add(e_idx)
                            continue
                        if (
                            ex_cls in SPANNING_STRING_CLASS_INDICES
                            and cls_idx in SUB_STRING_THERMAL_CLASS_INDICES
                            and area_e >= 1.35 * area_m
                            and (inter / max(1e-12, area_m)) >= 0.65
                        ):
                            already_hit = True
                            matched_existing_indices.add(e_idx)
                            break
                        if match_same_class_only and ex_cls != cls_idx:
                            continue
                        overlapping_existing.append((e_idx, epoly))
                        smaller = min(area_m, area_e)
                        larger = max(area_m, area_e)
                        union = area_m + area_e - inter
                        iou = inter / union if union > 1e-12 else 0.0
                        area_ratio = larger / smaller if smaller > 1e-12 else float("inf")
                        if area_ratio <= 5.5:
                            if iou >= float(overlap_iou_threshold) or (inter / smaller) >= float(containment_threshold):
                                already_hit = True
                                matched_existing_indices.add(e_idx)
                                break
                        else:
                            if (inter / area_m) >= float(containment_threshold):
                                already_hit = True
                                matched_existing_indices.add(e_idx)
                                break
                    if not already_hit and len(overlapping_existing) >= 2:
                        covered = float(unary_union([p for _, p in overlapping_existing]).intersection(comp_poly).area)
                        if (covered / area_m) >= float(containment_threshold):
                            already_hit = True
                            for hit_i, _ in overlapping_existing:
                                matched_existing_indices.add(hit_i)

                if already_hit:
                    skipped_already_detected += 1
                    if review_geojson_only:
                        imported_comp_polys.append((comp_poly, cls_idx))
                        best_conf = 0.0
                        best_cls_name = str(cls_entry["display_name"])
                        matched_model_row: dict[str, Any] = {}
                        for h_i, _ in overlapping_existing:
                            if 0 <= h_i < len(existing_det_rows):
                                r_c = float(existing_det_rows[h_i].get("confidence") or 0.0)
                                if r_c >= best_conf or not matched_model_row:
                                    best_conf = r_c
                                    matched_model_row = existing_det_rows[h_i]
                                    best_cls_name = str(existing_det_rows[h_i].get("class_display_name") or existing_det_rows[h_i].get("class_name") or best_cls_name)
                        rounded_sig_m = [[round(pt[0], 1), round(pt[1], 1)] for pt in obb_pts]
                        # HR-85-MANUAL-ID-COLLISION: Always include job_id in SQLite detection IDs
                        # so re-running the same orthomosaic + GeoJSON never collides with an older run's PK,
                        # while keeping `identity_scope=id_scope` for on-disk training feedback deduplication.
                        mdigest = hashlib.sha256(
                            json.dumps([str(job_id), id_scope, str(ortho_path), "matched", cls_idx, rounded_sig_m], separators=(",", ":")).encode("utf-8")
                        ).hexdigest()[:16]
                        conf_tag = f" · YOLO conf={best_conf:.2f} ({best_cls_name})" if best_conf > 0 else ""
                        matched_note = (f"[Detected by Model{conf_tag}] " + (raw_notes if raw_notes else f"Reference issue from {source_label}"))[:1000]
                        matched_geojson_review_items.append({
                            "annotation_id": f"man-det-{mdigest}",
                            "class_index": cls_idx,
                            "class_entry": cls_entry,
                            "polygon": obb_pts,
                            "training_polygon": _training_tile_obb_for_polygon(obb_pts, width, height),
                            "notes": matched_note,
                            "properties": props,
                            "matched_model_confidence": round(best_conf, 4) if best_conf > 0 else None,
                            "matched_model_class": best_cls_name,
                            "matched_model_row": matched_model_row,
                            "original_geojson_class": original_geojson_class_name,
                            "consolidated_for_thermal": was_consolidated_for_thermal,
                        })
                    continue

                # 2. Check against duplicates inside the same imported GeoJSON
                dup_internal = False
                area_m = float(comp_poly.area)
                for prev_poly, prev_cls in imported_comp_polys:
                    if match_same_class_only and prev_cls != cls_idx:
                        continue
                    if not comp_poly.intersects(prev_poly):
                        continue
                    inter = float(comp_poly.intersection(prev_poly).area)
                    if inter <= 0.0:
                        continue
                    smaller = min(area_m, float(prev_poly.area))
                    union = area_m + float(prev_poly.area) - inter
                    if (inter / union if union > 1e-12 else 0.0) >= float(overlap_iou_threshold) or (inter / smaller) >= 0.65:
                        dup_internal = True
                        break
                if dup_internal:
                    skipped_duplicate_in_geojson += 1
                    continue

                imported_comp_polys.append((comp_poly, cls_idx))
                rounded_sig = [[round(pt[0], 1), round(pt[1], 1)] for pt in obb_pts]
                stable_digest = hashlib.sha256(
                    json.dumps([str(job_id), id_scope, str(ortho_path), cls_idx, rounded_sig], separators=(",", ":")).encode("utf-8")
                ).hexdigest()[:16]
                ann_id = f"man-geo-{stable_digest}"
                train_obb = _training_tile_obb_for_polygon(obb_pts, width, height)
                missed_candidates.append({
                    "annotation_id": ann_id,
                    "class_index": cls_idx,
                    "class_entry": cls_entry,
                    "polygon": obb_pts,
                    "training_polygon": train_obb,
                    "notes": note_text[:1000],
                    "properties": props,
                    "original_geojson_class": original_geojson_class_name,
                    "consolidated_for_thermal": was_consolidated_for_thermal,
                })

    context = store.get_review_asset_context(job_id, ortho_path, _batch_in_progress=comparing)
    output_root = app_home / "reviewed_missed_issues" / context["project_id"]
    tp_project_root = app_home / "reviewed_confirmed_positives" / context["project_id"]
    if replace_asset_feedback:
        asset_sha = str((source_asset or {}).get("sha256") or "").strip() or None
        purge_reviewed_exports_for_asset(
            output_root=output_root, asset_path=ortho_path, asset_sha256=asset_sha, issues_sha256=issues_sha256
        )
        purge_reviewed_exports_for_asset(
            output_root=tp_project_root, asset_path=ortho_path, asset_sha256=asset_sha, issues_sha256=issues_sha256
        )
        _purge_auto_hard_negatives_for_asset(app_home, ortho_path, issues_sha256=issues_sha256)
    taxonomy = canonical_class_taxonomy()

    imported_ids, sample_count, missed_hotspots_1x_count, eff_refl_path = (
        _export_diagnose_and_persist_missed_candidates_stage(
            missed_candidates=missed_candidates,
            exclude_hotspots_from_2x_weight=exclude_hotspots_from_2x_weight,
            ortho_path=ortho_path,
            output_root=output_root,
            app_home=app_home,
            context=context,
            job_id=job_id,
            job=job,
            source_asset=source_asset,
            crs_text=crs_text,
            width=width,
            height=height,
            taxonomy=taxonomy,
            norm_mod_type=norm_mod_type,
            req_consolidate=req_consolidate,
            id_scope=id_scope,
            issues_sha256=issues_sha256,
            reflectance_map_path=reflectance_map_path,
            existing_rows=existing_rows,
            store=store,
            comparing=comparing,
            refresh_detection_module_association=refresh_detection_module_association,
        )
    )
    matched_geojson_imported_ids: list[str] = []
    retired_raw_model_count = 0
    if review_geojson_only:
        matched_geojson_imported_ids, retired_raw_model_count = _persist_review_geojson_only_matches_stage(
            matched_geojson_review_items=matched_geojson_review_items,
            existing_rows=existing_rows,
            ortho_path=ortho_path,
            app_home=app_home,
            context=context,
            job_id=job_id,
            source_asset=source_asset,
            crs_text=crs_text,
            width=width,
            height=height,
            taxonomy=taxonomy,
            norm_mod_type=norm_mod_type,
            req_consolidate=req_consolidate,
            id_scope=id_scope,
            issues_sha256=issues_sha256,
            reflectance_map_path=reflectance_map_path,
            store=store,
            comparing=comparing,
        )

    # 3. Auto-grade matched True Positives (1.0x positive feedback) & unmatched False Positives (2.0x hard negatives)
    confirmed_true_positive_count = 0
    penalized_false_positive_count = 0
    ignored_nested_in_string_count = len(nested_in_string_existing_indices - matched_existing_indices)

    for n_idx in sorted(nested_in_string_existing_indices - matched_existing_indices):
        n_row = existing_det_rows[n_idx]
        n_id = str(n_row.get("id") or "")
        if n_id and not n_id.startswith("man-"):
            try:
                store.set_detection_excluded(n_id, True)
                store.review_detection(
                    n_id,
                    {"status": "rejected", "notes": "[Ignored redundant sub-module box inside String Hot / CB Offline]"},
                )
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 1221", exc_info=True)

    confirmed_true_positive_count, penalized_false_positive_count = _grade_tps_and_penalize_fps_stage(
        review_geojson_only=review_geojson_only,
        reward_matched_positives=reward_matched_positives,
        penalize_unmatched_false_positives=penalize_unmatched_false_positives,
        matched_geojson_imported_ids=matched_geojson_imported_ids,
        matched_existing_indices=matched_existing_indices,
        nested_in_string_existing_indices=nested_in_string_existing_indices,
        existing_det_rows=existing_det_rows,
        by_index=by_index,
        source_label=source_label,
        job_id=job_id,
        run_id=run_id,
        id_scope=id_scope,
        ortho_path=ortho_path,
        width=width,
        height=height,
        app_home=app_home,
        context=context,
        taxonomy=taxonomy,
        norm_mod_type=norm_mod_type,
        req_consolidate=req_consolidate,
        issues_sha256=issues_sha256,
        store=store,
    )

    if not comparing:
        raw_j = store.get_raw_job_result(job_id)
        if isinstance(raw_j, dict) and isinstance(raw_j.get("result"), dict):
            upd_res = dict(raw_j["result"])
            upd_res["detection_count"] = upd_res["persisted_detection_count"] = store.active_detection_count(run_id)
            store.update_job(job_id, result=upd_res)
    # Compare all stages against identical, unchanged annotation references.
    stage_scores = {}
    previous_hits = None
    for stage, rows in (stage_predictions or {}).items():
        preds = []
        for row in rows:
            cls = int(row.get("class_index", 0))
            if by_index.get(cls, {}).get("name") in _LAYOUT_SKIP_CLASS_NAMES:
                continue
            poly = _to_comparison_poly(row.get("polygon") or [])
            if poly is not None:
                preds.append((poly, consolidate_class_index_for_technology(cls, norm_mod_type, consolidate=scoring_consolidated), float(row.get("confidence") or 0.0)))
        score = score_issue_detections(scoring_refs, preds, return_reference_matches=True)
        hits = set(score.pop("matched_reference_indices"))
        stage_scores[stage] = {k: score[k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")}
        if previous_hits is not None:
            stage_scores[stage].update(recovered=len(hits - previous_hits), lost=len(previous_hits - hits))
        previous_hits = hits
    if stage_scores:
        score = score_issue_detections(scoring_refs, ((p, c, float(r.get("confidence") or 0.0)) for p,c,r in zip(existing_polys,existing_classes,existing_det_rows)), return_reference_matches=True)
        hits = set(score.pop("matched_reference_indices"))
        final_stage = "after_module_normalization" if "after_vlm" in stage_scores else "after_vlm"
        stage_scores[final_stage] = {k: score[k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")}
        stage_scores[final_stage].update(recovered=len(hits - previous_hits), lost=len(previous_hits - hits))
    return {
        "status": "completed",
        "job_id": job_id,
        "asset_path": str(ortho_path),
        "stage_detection_metrics": stage_scores,
        "input_crs": input_crs.to_string(),
        "orthomosaic_crs": raster_crs.to_string(),
        "total_geojson_features": len(features),
        "existing_active_detections": len(existing_polys),
        "strict_detection_metrics": score_issue_detections(
            scoring_refs,
            ((poly, cls, float(row.get("confidence") or 0.0))
             for poly, cls, row in zip(existing_polys, existing_classes, existing_det_rows)),
            return_outcomes=True,
        ),
        "yoloe_recovery_metrics": _compute_yoloe_recovery_metrics_stage(
            scoring_refs,
            existing_polys,
            existing_classes,
            existing_det_rows,
            match_same_class=match_same_class_only,
        ),
        "cleared_existing_count": cleared_before_import,
        "imported_missed_count": len(imported_ids),
        "exclude_hotspots_from_2x_weight": bool(exclude_hotspots_from_2x_weight),
        "missed_hotspots_1x_count": missed_hotspots_1x_count,
        "missed_2x_count": len(imported_ids) - missed_hotspots_1x_count,
        "reflectance_map_used": bool(eff_refl_path) if missed_candidates else False,
        "imported_ids": imported_ids[:500],
        "already_detected_skipped": skipped_already_detected,
        "review_geojson_only": bool(review_geojson_only),
        "matched_geojson_imported_count": len(matched_geojson_imported_ids),
        "retired_raw_model_detections_count": retired_raw_model_count,
        "confirmed_true_positive_count": confirmed_true_positive_count,
        "penalized_false_positive_count": penalized_false_positive_count,
        "ignored_nested_in_string_count": ignored_nested_in_string_count,
        "duplicate_in_geojson_skipped": skipped_duplicate_in_geojson,
        "issues_sha256": issues_sha256,
        "layout_features_skipped": skipped_layout,
        "excluded_or_rejected_skipped": skipped_excluded_or_rejected,
        "unclassified_skipped": skipped_unclassified,
        "inapplicable_technology_skipped": skipped_inapplicable_tech,
        "non_polygon_skipped": skipped_non_polygon,
        "outside_or_invalid_skipped": skipped_outside_or_invalid,
        "reviewed_missed_issues_total_samples": sample_count,
        "dataset_path": str(output_root),
        "training_only": True,
    }
