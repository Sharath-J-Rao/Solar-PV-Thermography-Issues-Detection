"""Detection review, Save-All, missed-GeoJSON import, batch compare, and VLM triage HTTP routes."""
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..filesystem import PathBoundaryError, is_link_or_reparse_point, reject_linked_path_components, resolve_within_root
from ..schemas import (
    AttachReflectanceMapRequest,
    BatchDetectDiscoverRequest,
    CheckIssueInRawImagesRequest,
    ClearAllDetectionsRequest,
    DetectionEditRequest,
    DetectionSaveAllRequest,
    ImportMissedGeoJSONRequest,
    OpenManualWorkspaceRequest,
    ReviewDecisionRequest,
    ReviewedMissedIssueRequest,
)
from ..store import SQLiteStore, StoreError

try:
    from fastapi import APIRouter, HTTPException
except ImportError:  # pragma: no cover - headless worker/test fallback
    from ._headless import HeadlessAPIRouter as APIRouter, HeadlessHTTPException as HTTPException  # type: ignore[assignment,misc]


def _batch_reuse_key(model_digest, request, comparison, taxonomy):
    """Never reuse a result from a different model, output selection or comparison."""
    if not model_digest:
        return None
    data = request.model_dump()
    if data.get("model_classes"):
        data["model_classes"] = sorted(set(data["model_classes"]))
    files = []
    for field in ("asset_path", "reflectance_map_path"):
        if data.get(field):
            try:
                stat = Path(data[field]).stat()
            except OSError:
                return None
            files.append((field, stat.st_size, stat.st_mtime_ns))
    payload = [
        "field-v1", model_digest, taxonomy, files, data, comparison,
        os.environ.get("SOLARPV_FORCE_NMS_FREE", ""),
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _constrain_hosted_input_path(
    raw_value: str | None,
    *,
    hosted_data_root: Path | None,
    upload_root: Path | None = None,
    app_home: Path | None = None,
    label: str = "Input path",
) -> str | None:
    if raw_value is None or not str(raw_value).strip():
        return raw_value
    if hosted_data_root is None:
        return str(raw_value)
    candidate = Path(str(raw_value).strip()).expanduser()
    allowed_roots: list[Path] = [hosted_data_root.resolve()]
    if upload_root is not None:
        up_res = upload_root.resolve()
        if up_res not in allowed_roots:
            allowed_roots.append(up_res)
    if app_home is not None:
        staged_ai = (app_home / "cache" / "ai_detection_inputs").resolve()
        if staged_ai not in allowed_roots:
            allowed_roots.append(staged_ai)
    if not candidate.is_absolute():
        candidate = allowed_roots[0] / candidate
    for root in allowed_roots:
        try:
            reject_linked_path_components(root, candidate, label=label)
            resolved = resolve_within_root(root, candidate, label=label, must_exist=True)
            return str(resolved)
        except (PathBoundaryError, OSError, ValueError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/detection_actions.py:80", exc_info=True)
            continue
    raise ValueError(f"{label} is outside permitted hosted directories (SOLARPV_DATA_ROOT).")


def is_batch_training_feedback_job(job: dict[str, Any] | None) -> bool:
    """HR-91-BATCH-DETECT-ISOLATION: Only Batch Folder (reviewed-site) jobs feed training pools.

    Fresh-site Detection runs (Run Setup Options 1/2/3) persist review edits to SQLite & exports
    strictly for site delivery and NEVER cross-contaminate training feedback folders.
    """
    if not isinstance(job, dict):
        return False
    req = job.get("request") if isinstance(job.get("request"), dict) else {}
    if req.get("batch_id") or req.get("batch_geojson_compare"):
        return True
    if bool(req.get("allow_training_feedback", False)):
        return True
    res = job.get("result") if isinstance(job.get("result"), dict) else {}
    if res.get("batch_id") or res.get("batch_geojson_compare_summary"):
        return True
    return False


def save_reviewed_missed_issue(
    store: SQLiteStore,
    app_home: Path,
    job_id: str,
    request: ReviewedMissedIssueRequest,
    *,
    export_to_training: bool | None = None,
) -> dict[str, Any]:
    """Save a manually drawn OBB to SQLite; export to training pools ONLY for Batch Folder (reviewed-site) or GeoJSON-imported items."""
    from ..config import canonical_class_entries, canonical_class_taxonomy
    from ..annotation import AnnotationError as ReviewDatasetError, export_reviewed_missed_issue

    try:
        # Only IDs created by the existing Detect & Review Draw Box tool are accepted.
        if not request.annotation_id.startswith("man-"):
            raise ValueError("Select a manually drawn missed-issue box. Existing model detections are not duplicated into this dataset.")
        job = store.get_job_summary(job_id)
        if job is None or job.get("kind") != "inference" or job.get("status") != "completed":
            raise ValueError("Run inference to completion before saving missed issues to the training dataset.")
        source = Path(request.asset_path).expanduser().resolve(strict=True)
        result = job.get("result") or {}
        source_asset = None
        for item in result.get("assets") or []:
            try:
                if Path(str(item.get("asset_path", ""))).expanduser().resolve(strict=True) == source:
                    source_asset = item
                    break
            except (OSError, RuntimeError):
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/detection_actions.py:131", exc_info=True)
                continue
        if source_asset is None:
            raise ValueError("The selected image does not belong to this inference result.")
        if source_asset.get("coordinate_space") not in {"image_pixels", "georeferenced"}:
            raise ValueError("The selected asset does not have a supported source-image coordinate space.")
        width, height = int(source_asset.get("width") or 0), int(source_asset.get("height") or 0)
        if width < 1 or height < 1:
            raise ValueError("The selected image dimensions are unavailable.")
        context = store.get_review_asset_context(job_id, source)
        entries = sorted(canonical_class_entries(), key=lambda item: int(item["model_index"]))
        class_item = next((item for item in entries if int(item["model_index"]) == request.class_index), None)
        if class_item is None:
            raise ValueError("The selected class is not part of the canonical 41-class taxonomy.")

        from ..module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, consolidate_class_index_for_technology, normalize_module_type
        j_req_cfg = (job.get("request") or {}) if isinstance(job, dict) else {}
        run_mod_type = str(j_req_cfg.get("module_type") or result.get("module_type") or "")
        if run_mod_type.strip():
            try:
                _norm_rm = normalize_module_type(run_mod_type, allow_mixed=True)
            except ValueError:
                _norm_rm = "other"
            if _norm_rm in {"crystalline_silicon", "thin_film"} and str(class_item["name"]) in MODULE_TYPE_EXCLUDED_CLASS_NAMES[_norm_rm]:
                raise ValueError(
                    f"Class '{class_item['display_name']}' ({class_item['name']}) is not applicable to {_norm_rm} PV modules."
                )
        run_consolidate = bool(j_req_cfg.get("consolidate_technology_classes", True))
        train_cls_idx = consolidate_class_index_for_technology(int(request.class_index), run_mod_type, consolidate=run_consolidate)
        train_cls_item = next((item for item in entries if int(item["model_index"]) == train_cls_idx), class_item)
        is_1x_hotspot = bool(str(train_cls_item["name"]) == "hotspot" and j_req_cfg.get("exclude_hotspots_from_2x_weight", False))
        is_matched_tp = request.annotation_id.startswith("man-det-") or is_1x_hotspot
        taxonomy = canonical_class_taxonomy()
        _is_geojson_imported_ann = request.annotation_id.startswith(("man-det-", "man-geo-"))
        do_export_training = True if export_to_training is None else bool(export_to_training)
        if do_export_training:
            output_root = app_home / ("reviewed_confirmed_positives" if is_matched_tp else "reviewed_missed_issues") / context["project_id"]
            saved = export_reviewed_missed_issue(
                asset_path=source, polygon=request.polygon,
                class_id=int(train_cls_item["class_id"]), class_index=train_cls_idx,
                output_root=output_root, annotation_id=request.annotation_id,
                project_id=context["project_id"], job_id=job_id, taxonomy=taxonomy,
                oversample_missed=not is_matched_tp,
                module_type=run_mod_type, consolidate_classes=run_consolidate,
            )
            dataset_id: str | None = store.register_dataset(
                context["project_id"],
                "Reviewed Confirmed Positives" if is_matched_tp else "Reviewed Missed Issues",
                output_root,
                taxonomy_profile=taxonomy["name"],
                summary={
                    "kind": "reviewed_confirmed_positives" if is_matched_tp else "reviewed_missed_issues",
                    "training_only": True,
                    "class_count": 41,
                    "sample_count": saved["sample_count"],
                    "taxonomy_hash": taxonomy["hash"],
                },
            )
        else:
            output_root = None
            saved = {"image_path": "", "label_path": "", "dataset_yaml": None, "sample_count": 0}
            dataset_id = None
        extra_meas: dict[str, Any] = (
            {"imported_from_geojson": True, "model_matched": True, "geojson_match_state": "detected_by_model"}
            if is_matched_tp else {}
        )
        if source_asset.get("coordinate_space") == "image_pixels":
            try:
                from ..radiometry import is_mechanical_zero_class, measure_raw_frame_temperatures, mechanical_zero_measurement
                if is_mechanical_zero_class(request.class_index):
                    extra_meas.update(mechanical_zero_measurement())
                else:
                    tm_raw_m = measure_raw_frame_temperatures(source, [{"class_index": request.class_index, "polygon_px": request.polygon}])
                    if tm_raw_m and tm_raw_m[0]:
                        extra_meas.update(tm_raw_m[0])
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 149", exc_info=True)
        elif source_asset.get("coordinate_space") == "georeferenced":
            try:
                full_job = store.get_job(job_id) or {}
                full_res = full_job.get("result") if isinstance(full_job.get("result"), dict) else {}
                reg_attempts = (
                    ((full_res.get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
                    or ((full_res.get("registration") or {}).get("registration_attempts"))
                    or []
                )
                registered_frames = [
                    row for row in reg_attempts
                    if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
                ]
                if registered_frames:
                    from ..inference import project_ortho_box_to_nearest_raw_frames
                    from ..radiometry import (
                        is_mechanical_zero_class,
                        measure_raw_frame_temperatures,
                        mechanical_zero_measurement,
                        reconcile_multiframe_glare_temperatures,
                    )
                    near_paths, near_markers = project_ortho_box_to_nearest_raw_frames(
                        request.polygon, registered_frames, top_k=4
                    )
                    if near_paths:
                        extra_meas["nearest_raw_images"] = list(near_paths)
                    if near_markers:
                        extra_meas["raw_image_markers"] = list(near_markers)
                    if is_mechanical_zero_class(request.class_index):
                        extra_meas.update(mechanical_zero_measurement())
                    elif near_markers:
                        views_tm = []
                        for pm in near_markers[:2]:
                            if pm.get("inside_frame") and pm.get("image_path") and pm.get("polygon_px"):
                                try:
                                    tm_list = measure_raw_frame_temperatures(
                                        pm["image_path"], [{"class_index": request.class_index, "polygon_px": pm["polygon_px"]}]
                                    )
                                    if tm_list and tm_list[0]:
                                        views_tm.append(tm_list[0])
                                except Exception:
                                    logging.getLogger(__name__).debug("Non-fatal fallback path at line 191", exc_info=True)
                        if views_tm:
                            extra_meas.update(reconcile_multiframe_glare_temperatures(views_tm))
                eff_refl = str(
                    (full_job.get("request") or {}).get("reflectance_map_path")
                    or full_res.get("reflectance_map_path")
                    or ""
                ).strip()
                if eff_refl and "t_max_c" not in extra_meas:
                    from ..inference_paths import resolve_orthomosaic_or_zip_path
                    from ..radiometry import measure_reflectance_map_temperatures
                    tm_refl = measure_reflectance_map_temperatures(
                        resolve_orthomosaic_or_zip_path(eff_refl),
                        [{"class_index": request.class_index, "polygon": request.polygon}],
                        ortho_transform=source_asset.get("transform"),
                        ortho_crs=source_asset.get("crs_wkt") or source_asset.get("crs"),
                        ortho_width=width,
                        ortho_height=height,
                    )
                    if tm_refl and tm_refl[0]:
                        extra_meas.update(tm_refl[0])
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 213", exc_info=True)

        try:
            from ..missed_diagnostics import diagnose_missed_issue
            extra_meas["missed_diagnosis"] = diagnose_missed_issue(
                app_home=app_home,
                store=store,
                job_id=job_id,
                detection_id=request.annotation_id,
                asset_path=source,
                polygon=request.polygon,
                class_index=int(request.class_index),
                class_name=str(class_item["name"]),
                origin="manual_added",
                near_markers=extra_meas.get("raw_image_markers"),
                probe_model=False,
            )
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 231", exc_info=True)

        if train_cls_idx != int(request.class_index):
            extra_meas["source_class_name"] = str(class_item["name"])
            extra_meas["consolidated_for_thermal"] = True
        record = store.record_reviewed_missed_issue(
            job_id=job_id, asset_id=context["asset_id"], dataset_id=dataset_id,
            annotation_id=request.annotation_id, model_index=train_cls_idx,
            class_id=int(train_cls_item["class_id"]), class_name=str(train_cls_item["name"]),
            class_display_name=str(train_cls_item["display_name"]), polygon=request.polygon,
            coordinate_space=str(source_asset.get("coordinate_space")), width=width, height=height,
            sample_image_path=saved["image_path"], sample_label_path=saved["label_path"],
            notes=request.notes,
            review_status=getattr(request, "review_status", "confirmed") or "confirmed",
            extra_measurement=extra_meas,
        )
        return {**saved, **record, **extra_meas,
                "dataset_path": str(output_root) if output_root is not None else None,
                "dataset_yaml": saved["dataset_yaml"], "sample_count": saved["sample_count"],
                "active_class_indices": [train_cls_idx],
                "training_only": do_export_training,
                "exported_to_training": do_export_training,
                "taxonomy_profile": taxonomy["name"]}
    except (ReviewDatasetError, StoreError, OSError, ValueError, StopIteration) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



def _remeasure_edited_detection(
    store: SQLiteStore,
    job_id: str,
    detection_id: str,
    asset_path: str,
    class_index: int,
    class_name: str,
    polygon: list[list[float]],
) -> dict[str, Any]:
    """Re-compute raw-image projection and calibrated temperatures when an OBB's geometry or class is edited."""
    from ..radiometry import (
        is_mechanical_zero_class,
        measure_raw_frame_temperatures,
        measure_reflectance_map_temperatures,
        mechanical_zero_measurement,
        reconcile_multiframe_glare_temperatures,
    )

    updates: dict[str, Any] = {}
    is_mech = is_mechanical_zero_class(class_index, class_name)
    if is_mech:
        updates.update(mechanical_zero_measurement())

    try:
        raw_job = store.get_raw_job_result(job_id) or {}
        job_req = store.get_job_request(job_id) or {}
        req_doc = job_req.get("request") if isinstance(job_req.get("request"), dict) else {}
        res_doc = raw_job.get("result") if isinstance(raw_job.get("result"), dict) else {}
        run_id = str(raw_job.get("run_id") or "")
        existing_rows = store.list_detections_by_ids(run_id, [detection_id]) if run_id else []
        prev_row = existing_rows[0] if existing_rows else {}
        prev_poly = ((prev_row.get("geometry") or {}).get("polygon") if isinstance(prev_row.get("geometry"), dict) else None) or []
        prev_cls = prev_row.get("model_index", prev_row.get("class_index"))
        was_mech = is_mechanical_zero_class(prev_cls) or prev_row.get("measurement_state") == "mechanical_zero"
        poly_changed = (prev_poly != polygon)

        target_resolved = Path(asset_path).expanduser().resolve(strict=False)
        matched_asset = None
        for a in (res_doc.get("assets") or []):
            if not isinstance(a, dict):
                continue
            ap = str(a.get("asset_path") or a.get("path") or "").strip()
            if ap and Path(ap).expanduser().resolve(strict=False) == target_resolved:
                matched_asset = a
                break

        coord_space = (matched_asset or {}).get("coordinate_space") or ((prev_row.get("geometry") or {}).get("coordinate_space"))
        if coord_space == "image_pixels":
            if not is_mech and (poly_changed or was_mech or prev_row.get("t_max_c") is None) and target_resolved.is_file():
                tm_raw = measure_raw_frame_temperatures(
                    target_resolved, [{"class_index": class_index, "class_name": class_name, "polygon_px": polygon}]
                )
                if tm_raw and tm_raw[0]:
                    updates.update(tm_raw[0])
            return updates

        reg_attempts = (
            ((res_doc.get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
            or ((res_doc.get("registration") or {}).get("registration_attempts"))
            or []
        )
        registered_frames = [
            row for row in reg_attempts
            if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
        ]
        near_markers = list(prev_row.get("raw_image_markers") or [])
        if registered_frames and (poly_changed or not near_markers):
            from ..inference import project_ortho_box_to_nearest_raw_frames
            pref = {str(prev_row["source_image"])} if prev_row.get("source_image") else set()
            near_paths, proj_markers = project_ortho_box_to_nearest_raw_frames(
                polygon, registered_frames, preferred_image_names=pref, top_k=4
            )
            if proj_markers:
                updates["nearest_raw_images"] = list(near_paths)
                updates["raw_image_markers"] = list(proj_markers)
                near_markers = list(proj_markers)

        if is_mech:
            return updates

        if not (poly_changed or was_mech or prev_row.get("t_max_c") is None):
            return updates

        if near_markers:
            views_tm = []
            for pm in near_markers[:2]:
                if isinstance(pm, dict) and pm.get("inside_frame") and pm.get("image_path") and pm.get("polygon_px"):
                    try:
                        tm_list = measure_raw_frame_temperatures(
                            pm["image_path"], [{"class_index": class_index, "class_name": class_name, "polygon_px": pm["polygon_px"]}]
                        )
                        if tm_list and tm_list[0] and tm_list[0].get("t_max_c") is not None:
                            views_tm.append(tm_list[0])
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback path at line 350", exc_info=True)
            if views_tm:
                updates.update(reconcile_multiframe_glare_temperatures(views_tm))

        eff_refl = str(
            req_doc.get("reflectance_map_path")
            or res_doc.get("reflectance_map_path")
            or (matched_asset or {}).get("reflectance_map_path")
            or ""
        ).strip()
        if eff_refl and updates.get("t_max_c") is None:
            from ..inference_paths import resolve_orthomosaic_or_zip_path
            tm_refl = measure_reflectance_map_temperatures(
                resolve_orthomosaic_or_zip_path(eff_refl),
                [{"class_index": class_index, "class_name": class_name, "polygon": polygon}],
                ortho_transform=(matched_asset or {}).get("transform"),
                ortho_crs=(matched_asset or {}).get("crs_wkt") or (matched_asset or {}).get("crs"),
                ortho_width=int((matched_asset or {}).get("width") or 0) or None,
                ortho_height=int((matched_asset or {}).get("height") or 0) or None,
            )
            if tm_refl and tm_refl[0]:
                updates.update(tm_refl[0])
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback path at line 373", exc_info=True)
    return updates


def edit_detection_action(
    store: SQLiteStore, job_id: str, detection_id: str, request: DetectionEditRequest,
    refresh_detection_module_association: Callable[[str, str], Any],
) -> dict[str, Any]:
    """Share the authoritative class/OBB edit path between REST and Co-Pilot actions."""
    from ..config import load_class_map

    class_map = load_class_map()
    class_entry = class_map.model_by_index.get(int(request.class_index))
    if class_entry is None:
        raise HTTPException(status_code=422, detail="The selected class is not in the canonical 41-class taxonomy.")
    job_doc = store.get_job_summary(job_id) or {}
    raw_job_mod = str(((job_doc.get("request") or {}).get("module_type")) or ((job_doc.get("result") or {}).get("module_type")) or "").strip()
    if raw_job_mod:
        from ..module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
        try:
            norm_job_mod = normalize_module_type(raw_job_mod, allow_mixed=True)
        except ValueError:
            norm_job_mod = "other"
        if norm_job_mod in {"crystalline_silicon", "thin_film"} and str(class_entry["name"]) in MODULE_TYPE_EXCLUDED_CLASS_NAMES[norm_job_mod]:
            raise HTTPException(
                status_code=422,
                detail=f"Class '{class_entry['display_name']}' is not applicable to {norm_job_mod} PV modules.",
            )
    try:
        meas_updates = _remeasure_edited_detection(
            store,
            job_id=job_id,
            detection_id=detection_id,
            asset_path=request.asset_path,
            class_index=int(request.class_index),
            class_name=str(class_entry["name"]),
            polygon=request.polygon,
        )
        result = store.edit_detection_geometry_and_class(
            job_id=job_id,
            detection_id=detection_id,
            asset_path=request.asset_path,
            class_index=int(request.class_index),
            class_id=int(class_entry["class_id"]),
            class_name=str(class_entry["name"]),
            class_display_name=str(class_entry["display_name"]),
            polygon=request.polygon,
            measurement_updates=meas_updates or None,
        )
        association = refresh_detection_module_association(job_id, detection_id)
        if association is not None:
            result["module_id"] = association.get("module_id")
            result["module_association"] = association
        return result
    except StoreError as exc:
        message = str(exc)
        status_code = 404 if message.startswith("Unknown detection") else 422
        raise HTTPException(status_code=status_code, detail=message) from exc



def build_actions_router(*, store: SQLiteStore, app_home: Path,
                         refresh_detection_module_association: Callable[[str, str], Any],
                         hosted_data_root: Path | None = None,
                         upload_root: Path | None = None,
                         settings: Any = None,
                         ui_state: Any = None,
                         inference_dispatch_mode: str = "local",
                         pump_inference_queue: Any = None) -> APIRouter:
    """Reuse the authoritative store and module-association updater."""
    router = APIRouter()

    def _sync_job_latest_detection_summary(target_job_id: str) -> int | None:
        """Keep jobs.result_json detection_count and class_counts synchronized with the latest saved SQLite review state."""
        try:
            raw_job = store.get_raw_job_result(target_job_id) if hasattr(store, "get_raw_job_result") else store.get_job(target_job_id)
            if not isinstance(raw_job, dict) or raw_job.get("kind") != "inference":
                return None
            run_id = str(raw_job.get("run_id") or "")
            if not run_id:
                return None
            active_rows = store.list_detections(run_id, limit=200000, include_retired=False, include_excluded=False)
            active_count = len(active_rows)
            cls_counts: dict[str, int] = {}
            for r in active_rows:
                cname = str(r.get("class_name") or f"class_{r.get('model_index', 0)}")
                cls_counts[cname] = cls_counts.get(cname, 0) + 1
            res_doc = dict(raw_job.get("result") or {})
            res_doc["detection_count"] = active_count
            res_doc["persisted_detection_count"] = active_count
            res_doc["last_saved_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            summary_obj = dict(res_doc.get("summary") or {})
            summary_obj["detection_count"] = active_count
            summary_obj["class_counts"] = [
                {"class_name": k, "count": v}
                for k, v in sorted(cls_counts.items(), key=lambda kv: (-kv[1], kv[0]))
            ]
            res_doc["summary"] = summary_obj
            if isinstance(res_doc.get("assets"), list) and len(res_doc["assets"]) == 1 and isinstance(res_doc["assets"][0], dict):
                a0 = dict(res_doc["assets"][0])
                a0["detection_count"] = active_count
                res_doc["assets"] = [a0]
            store.update_job(target_job_id, result=res_doc)
            return active_count
        except Exception:
            logging.getLogger(__name__).debug("Could not synchronize detection summary for job %s", target_job_id, exc_info=True)
            return None


    def _purge_tp_feedback_for_detection_id(detection_id: str) -> None:
        try:
            ctx = store.get_detection_inference_context(detection_id)
            if ctx and ctx.get("project_id") and ctx.get("job_id"):
                from ..annotation import remove_confirmed_positive_feedback_for_detection
                remove_confirmed_positive_feedback_for_detection(
                    app_home / "reviewed_confirmed_positives" / str(ctx["project_id"]),
                    job_id=str(ctx["job_id"]),
                    detection_id=detection_id,
                    asset_path=ctx.get("asset_path"),
                )
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 493", exc_info=True)

    def _detection_allows_training_feedback(detection_id: str, job_id: str = "") -> bool:
        jid = str(job_id or "").strip()
        if not jid:
            try:
                ctx = store.get_detection_inference_context(detection_id)
                jid = str((ctx or {}).get("job_id") or "").strip()
            except Exception:
                return False
        if not jid:
            return False
        try:
            jdoc = store.get_job_summary(jid)
        except Exception:
            return False
        return is_batch_training_feedback_job(jdoc)

    @router.post("/api/v1/detections/{detection_id}/review")
    def review_detection(detection_id: str, request: ReviewDecisionRequest) -> dict[str, Any]:
        try:
            from ..negative_samples import remove_reviewer_hard_negative_crop, sync_reviewer_hard_negative_crop
            res = store.review_detection(detection_id, request.model_dump())
            allow_train = _detection_allows_training_feedback(detection_id)
            st_norm = str(request.status or "").strip()
            if st_norm == "rejected":
                _purge_tp_feedback_for_detection_id(detection_id)
            if allow_train:
                if st_norm == "rejected":
                    sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id="", detection_id=detection_id)
                elif st_norm in {"confirmed", "needs_review"}:
                    remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id="", detection_id=detection_id)
                    if st_norm == "confirmed":
                        try:
                            from ..annotation import sync_confirmed_positive_feedback_for_detection
                            sync_confirmed_positive_feedback_for_detection(
                                store=store, app_home=app_home, job_id="", detection_id=detection_id
                            )
                        except Exception:
                            logging.getLogger(__name__).debug("Non-fatal fallback path at line 513", exc_info=True)
            return res
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/v1/detections/{detection_id}/exclude")
    def exclude_detection(detection_id: str) -> dict[str, Any]:
        """Exclude a false detection from normal review exports; harvest 2.0x hard negative ONLY for Batch (reviewed-site) jobs."""
        try:
            from ..negative_samples import sync_reviewer_hard_negative_crop
            res = store.set_detection_excluded(detection_id, True)
            _purge_tp_feedback_for_detection_id(detection_id)
            if _detection_allows_training_feedback(detection_id):
                sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id="", detection_id=detection_id)
            return res
        except StoreError as exc:
            raise HTTPException(status_code=404 if str(exc).startswith("Unknown detection") else 422, detail=str(exc)) from exc

    @router.post("/api/v1/detections/{detection_id}/undo")
    def undo_detection_action(detection_id: str) -> dict[str, Any]:
        """Restore the last review, exclusion, class or OBB action for one detection."""
        try:
            context = store.get_detection_inference_context(detection_id)
            result = store.undo_last_detection_action(detection_id)
            restored = result.get("restored") or {}
            if restored.get("class_index") is not None:
                from ..config import inference_display_name, load_class_map
                entry = load_class_map().model_by_index.get(int(restored["class_index"]))
                if entry:
                    restored["class_name"] = entry["name"]
                    restored["class_display_name"] = inference_display_name(entry)
                    result["restored"] = restored
            if context:
                from ..negative_samples import remove_reviewer_hard_negative_crop
                if not restored.get("excluded") and str(restored.get("review_status") or "") != "rejected":
                    remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=str(context["job_id"]), detection_id=detection_id)
                try:
                    from ..annotation import remove_confirmed_positive_feedback_for_detection, sync_confirmed_positive_feedback_for_detection
                    if not restored.get("excluded") and str(restored.get("review_status") or "") == "confirmed":
                        sync_confirmed_positive_feedback_for_detection(
                            store=store, app_home=app_home, job_id=str(context["job_id"]), detection_id=detection_id
                        )
                    elif context.get("project_id"):
                        remove_confirmed_positive_feedback_for_detection(
                            app_home / "reviewed_confirmed_positives" / str(context["project_id"]),
                            job_id=str(context["job_id"]),
                            detection_id=detection_id,
                        )
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback path at line 561", exc_info=True)
                association = refresh_detection_module_association(context["job_id"], detection_id)
                if association is not None:
                    result["module_id"] = association.get("module_id")
                    result["module_association"] = association
            return result
        except StoreError as exc:
            message = str(exc)
            raise HTTPException(status_code=404 if message.startswith("Unknown detection") else 422, detail=message) from exc

    @router.post("/api/v1/detect/{job_id}/detections/{detection_id}/edit")
    def edit_detection(job_id: str, detection_id: str, request: DetectionEditRequest) -> dict[str, Any]:
        """Persist class reclassification and OBB geometry edits for one source image."""
        try:
            safe_asset = _constrain_hosted_input_path(
                request.asset_path, hosted_data_root=hosted_data_root,
                upload_root=upload_root, app_home=app_home, label="Review asset path",
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        safe_req = request.model_copy(update={"asset_path": safe_asset}) if safe_asset != request.asset_path else request
        edited_res = edit_detection_action(store, job_id, detection_id, safe_req, refresh_detection_module_association)
        if _detection_allows_training_feedback(detection_id, job_id):
            try:
                from ..annotation import sync_confirmed_positive_feedback_for_detection
                sync_confirmed_positive_feedback_for_detection(
                    store=store, app_home=app_home, job_id=job_id, detection_id=detection_id, asset_path=safe_req.asset_path
                )
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 589", exc_info=True)
        return edited_res

    @router.get("/api/v1/runs/{run_id}/lineage")
    def get_run_lineage(run_id: str) -> dict[str, Any]:
        lineage = store.get_run_lineage(run_id)
        if lineage is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        return lineage

    @router.post("/api/v1/detect/{job_id}/reviewed-missed-issues")
    def add_reviewed_missed_issue(job_id: str, request: ReviewedMissedIssueRequest) -> dict[str, Any]:
        try:
            safe_asset = _constrain_hosted_input_path(
                request.asset_path, hosted_data_root=hosted_data_root,
                upload_root=upload_root, app_home=app_home, label="Review asset path",
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        safe_req = request.model_copy(update={"asset_path": safe_asset}) if safe_asset != request.asset_path else request
        return save_reviewed_missed_issue(store, app_home, job_id, safe_req)

    @router.post("/api/v1/detect/{job_id}/import-missed-geojson")
    def import_missed_geojson(job_id: str, request: ImportMissedGeoJSONRequest) -> dict[str, Any]:
        """Diff a manual GeoJSON against active orthomosaic detections and import only missed issues into the run & Reviewed Missed Issues."""
        from ..missed_geojson_import import MissedGeoJSONImportError, import_missed_issues_from_geojson
        try:
            safe_asset = _constrain_hosted_input_path(
                request.asset_path, hosted_data_root=hosted_data_root,
                upload_root=upload_root, app_home=app_home, label="Orthomosaic asset path",
            )
            safe_refl = _constrain_hosted_input_path(
                request.reflectance_map_path, hosted_data_root=hosted_data_root,
                upload_root=upload_root, app_home=app_home, label="Reflectance map path",
            )
            safe_geojson = _constrain_hosted_input_path(
                request.geojson_path, hosted_data_root=hosted_data_root,
                upload_root=upload_root, app_home=app_home, label="Manual GeoJSON path",
            )
            return import_missed_issues_from_geojson(
                store=store,
                app_home=app_home,
                job_id=job_id,
                asset_path=safe_asset,
                reflectance_map_path=safe_refl,
                geojson_path=safe_geojson,
                geojson_data=request.geojson_data,
                geojson_crs=request.geojson_crs,
                default_class_index=request.default_class_index,
                use_default_class_for_unclassified=bool(request.use_default_class_for_unclassified),
                match_same_class_only=bool(request.match_same_class_only),
                include_layout_features=bool(request.include_layout_features),
                replace_existing=bool(request.replace_existing),
                review_geojson_only=bool(request.review_geojson_only),
                reward_matched_positives=bool(request.reward_matched_positives),
                penalize_unmatched_false_positives=bool(request.penalize_unmatched_false_positives),
                exclude_hotspots_from_2x_weight=bool(request.exclude_hotspots_from_2x_weight),
                overlap_iou_threshold=float(request.overlap_iou_threshold),
                containment_threshold=float(request.containment_threshold),
                min_area_px=float(request.min_area_px),
                refresh_detection_module_association=refresh_detection_module_association,
            )
        except (MissedGeoJSONImportError, StoreError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


    @router.post("/api/v1/detect/{job_id}/check-issue-in-raw-images")
    def check_orthomosaic_issue_in_raw_images(job_id: str, request: CheckIssueInRawImagesRequest) -> dict[str, Any]:
        """Verify whether a missed/selected orthomosaic issue is physically present in covering raw drone images and diagnose why it was missed."""
        from ..missed_diagnostics import check_issue_in_raw_images

        safe_asset = request.asset_path
        safe_raw = request.raw_folder_path
        safe_cal = request.calibration_path
        if hosted_data_root is not None:
            try:
                safe_asset = _constrain_hosted_input_path(
                    safe_asset, hosted_data_root=hosted_data_root,
                    upload_root=upload_root, app_home=app_home, label="Orthomosaic asset path",
                )
                safe_raw = _constrain_hosted_input_path(
                    safe_raw, hosted_data_root=hosted_data_root,
                    upload_root=upload_root, app_home=app_home, label="Raw images folder path",
                )
                safe_cal = _constrain_hosted_input_path(
                    safe_cal, hosted_data_root=hosted_data_root,
                    upload_root=upload_root, app_home=app_home, label="Calibration file path",
                )
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        try:
            return check_issue_in_raw_images(
                app_home=app_home,
                store=store,
                job_id=job_id,
                polygon=request.polygon,
                class_index=int(request.class_index),
                detection_id=request.detection_id,
                asset_path=safe_asset,
                raw_folder_path=safe_raw,
                calibration_path=safe_cal,
                calibration_crs=request.calibration_crs,
                probe_model=bool(request.probe_model),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/detect/{job_id}/missed-diagnostics-log")
    def get_job_missed_diagnostics_log(job_id: str, limit: int = 200) -> dict[str, Any]:
        """Return structured missed-detection diagnostic records for this inference job and the on-disk log file location."""
        from ..missed_diagnostics import missed_diagnostics_log_paths

        txt_path, jsonl_path = missed_diagnostics_log_paths(app_home)
        safe_limit = max(1, min(1000, int(limit)))
        entries: list[dict[str, Any]] = []
        if jsonl_path.is_file() and not is_link_or_reparse_point(jsonl_path):
            try:
                for line in reversed(jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines()):
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    if isinstance(rec, dict) and (job_id in {"all", "*"} or str(rec.get("job_id") or "") == str(job_id)):
                        rec.setdefault("recorded_utc", rec.get("diagnosed_at_utc") or "")
                        rec.setdefault("reason_summary", rec.get("summary") or rec.get("reason_label") or "")
                        entries.append(rec)
                        if len(entries) >= safe_limit:
                            break
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 717", exc_info=True)
        return {
            "job_id": job_id,
            "log_file_path": str(txt_path),
            "jsonl_file_path": str(jsonl_path),
            "count": len(entries),
            "entries": entries,
        }

    @router.get("/api/v1/detect/{job_id}/missed-diagnostics-log/download", response_model=None)
    def download_job_missed_diagnostics_log(job_id: str):
        """Download a formatted plain-text log of added/imported missed issues and root-cause diagnostics for one run."""
        from fastapi.responses import Response
        payload = get_job_missed_diagnostics_log(job_id, limit=1000)
        rows = payload.get("entries") or []
        lines = [
            f"=== SolarPV Added / Imported Missed-Issue Diagnostics Log (Run: {job_id}) ===",
            f"Total Entries: {len(rows)}",
            "",
        ]
        if not rows:
            lines.append("No added or GeoJSON-imported missed-issue diagnostic entries recorded for this run.")
        for idx, rec in enumerate(rows, start=1):
            ts = rec.get("recorded_utc") or rec.get("diagnosed_at_utc") or ""
            rs = rec.get("reason_summary") or rec.get("summary") or rec.get("reason_label") or ""
            lines.append(
                f"{idx}. [{ts}] id={rec.get('detection_id')} | class={rec.get('class_name')} | "
                f"origin={rec.get('origin') or 'added'} | reason={rec.get('reason_code')}: {rs}"
            )
        fname = f"missed_issues_{str(job_id)[:12]}.log"
        return Response(
            content=("\n".join(lines) + "\n").encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @router.post("/api/v1/detect/{job_id}/class-only-negative-feedback")
    def send_class_only_negative_feedback(job_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Export tiles for selected false classes as class-only 2.0x negative training feedback without penalizing other defect classes."""
        from ..negative_samples import export_class_only_negative_tiles
        body = payload if isinstance(payload, dict) else {}
        raw_cls = body.get("class_indices") or []
        if not isinstance(raw_cls, list) or not raw_cls:
            raise HTTPException(status_code=422, detail="Provide at least one class index in class_indices.")
        try:
            safe_asset = _constrain_hosted_input_path(
                body.get("asset_path"),
                hosted_data_root=hosted_data_root,
                upload_root=upload_root,
                app_home=app_home,
                label="Asset path",
            )
            res = export_class_only_negative_tiles(
                store=store,
                app_home=app_home,
                job_id=job_id,
                class_indices=[int(c) for c in raw_cls],
                asset_path=safe_asset,
                max_tiles=int(body.get("max_tiles") or 32),
                negative_weight=float(body.get("negative_weight") or 2.0),
                retire_from_review=bool(body.get("retire_from_review", True)),
            )
            if int(res.get("retired_count") or 0) > 0:
                _sync_job_latest_detection_summary(job_id)
            return res
        except HTTPException:
            raise
        except (StoreError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/detect/{job_id}/clear-all")
    def clear_all_job_detections(job_id: str, request: ClearAllDetectionsRequest | None = None) -> dict[str, Any]:
        """Retire all active detections on the run (or one asset) so a manually reviewed GeoJSON can be imported cleanly."""
        from ..annotation import delete_reviewed_exports_bulk, remove_confirmed_positive_feedback_bulk
        try:
            job = store.get_job_summary(job_id)
            if job is None or job.get("kind") != "inference" or job.get("status") != "completed":
                raise HTTPException(status_code=422, detail="Clear All requires a completed inference job.")
            safe_asset = _constrain_hosted_input_path(
                request.asset_path if request else None,
                hosted_data_root=hosted_data_root,
                upload_root=upload_root,
                app_home=app_home,
                label="Asset path",
            )
            cleared = store.clear_all_detections(job_id, asset_path=safe_asset)
            _sync_job_latest_detection_summary(job_id)
            project_id = str(job.get("project_id") or "")
            cleared_ids = [str(cid) for cid in (cleared.get("cleared_ids") or []) if str(cid or "").strip()]
            if project_id and cleared_ids:
                review_output_root = app_home / "reviewed_missed_issues" / project_id
                tp_clear_root = app_home / "reviewed_confirmed_positives" / project_id
                man_ids = [cid for cid in cleared_ids if cid.startswith("man-")]
                model_ids = [cid for cid in cleared_ids if not cid.startswith("man-")]
                try:
                    if man_ids:
                        delete_reviewed_exports_bulk(output_root=review_output_root, annotation_ids=man_ids)
                        delete_reviewed_exports_bulk(output_root=tp_clear_root, annotation_ids=man_ids)
                    if model_ids:
                        remove_confirmed_positive_feedback_bulk(
                            tp_clear_root, job_id=job_id, detection_ids=model_ids, asset_path=safe_asset
                        )
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal bulk feedback cleanup skip in clear-all", exc_info=True)
            return cleared
        except HTTPException:
            raise
        except (StoreError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


    @router.post("/api/v1/detect/discover-batch-pairs")
    def discover_batch_orthomosaic_geojson_pairs(request: BatchDetectDiscoverRequest) -> dict[str, Any]:
        """Discover (orthomosaic, GeoJSON) pairs recursively for the Detect & Review Batch Folder tab."""
        from ..batch_detect_compare import BatchDetectCompareError, discover_batch_detect_pairs

        safe_root = request.source_root
        if hosted_data_root is not None:
            try:
                safe_root = _constrain_hosted_input_path(
                    safe_root,
                    hosted_data_root=hosted_data_root,
                    upload_root=upload_root,
                    app_home=app_home,
                    label="Batch detection folder",
                ) or safe_root
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        safe_master = request.master_geojson_path
        if safe_master and hosted_data_root is not None:
            try:
                safe_master = _constrain_hosted_input_path(
                    safe_master,
                    hosted_data_root=hosted_data_root,
                    upload_root=upload_root,
                    app_home=app_home,
                    label="Master GeoJSON",
                ) or safe_master
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        try:
            safe_sels = None
            if getattr(request, "selected_tif_paths", None):
                safe_sels = []
                for sp in request.selected_tif_paths:
                    if not str(sp).strip():
                        continue
                    if hosted_data_root is not None:
                        safe_sels.append(_constrain_hosted_input_path(str(sp), hosted_data_root=hosted_data_root, upload_root=upload_root, app_home=app_home, label="Selected orthomosaic") or str(sp))
                    else:
                        safe_sels.append(str(sp))
            return discover_batch_detect_pairs(
                safe_root,
                default_module_type=request.module_type,
                master_geojson_path=safe_master,
                selected_tif_paths=safe_sels,
            )
        except (BatchDetectCompareError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/detect/open-manual-workspace")
    def open_manual_workspace(request: OpenManualWorkspaceRequest) -> dict[str, Any]:
        """Create an empty completed Detect & Review workspace from an orthomosaic (+ optional Thermal Reflectance Map) without running YOLO."""
        import uuid
        from ..config import canonical_class_entries, inference_display_name
        from ..inference_paths import resolve_orthomosaic_or_zip_path
        from ..ingest import inspect_asset
        from ..module_types import normalize_module_type

        try:
            safe_raw = _constrain_hosted_input_path(
                request.asset_path,
                hosted_data_root=hosted_data_root,
                upload_root=upload_root,
                app_home=app_home,
                label="Orthomosaic or image path",
            )
            resolved_asset = resolve_orthomosaic_or_zip_path(safe_raw)
            resolved_refl_str: str | None = None
            if request.reflectance_map_path and str(request.reflectance_map_path).strip():
                safe_refl = _constrain_hosted_input_path(
                    request.reflectance_map_path,
                    hosted_data_root=hosted_data_root,
                    upload_root=upload_root,
                    app_home=app_home,
                    label="Reflectance map path",
                )
                resolved_refl_str = str(resolve_orthomosaic_or_zip_path(safe_refl))
            info = inspect_asset(resolved_asset, calculate_hash=False)
            if not info.width or not info.height:
                raise ValueError("Selected asset has invalid pixel dimensions.")
            mod_type = normalize_module_type(request.module_type, allow_mixed=True)
            project = store.ensure_default_project()
            project_id = str(project["id"])
            job_id = uuid.uuid4().hex
            coord_space = "georeferenced" if (info.kind == "raster" and info.crs and info.transform) else "image_pixels"
            asset_record = {
                "asset_path": str(resolved_asset),
                "asset_name": resolved_asset.name,
                "label": resolved_asset.name,
                "kind": info.kind,
                "status": "clean",
                "coordinate_space": coord_space,
                "measurement_state": "radiometric_calibrated" if resolved_refl_str else "unavailable",
                "reflectance_map_path": resolved_refl_str,
                "width": int(info.width),
                "height": int(info.height),
                "crs": info.crs,
                "crs_wkt": getattr(info, "crs_wkt", None),
                "transform": list(info.transform) if info.transform else None,
                "tile_count": 0,
                "processed_tile_count": 0,
                "detection_count": 0,
                "detections": [],
            }
            classes_payload = [
                {
                    "index": int(c["model_index"]),
                    "name": str(c["name"]),
                    "display_name": inference_display_name(c),
                    "class_id": int(c["class_id"]),
                    "group": str(c.get("group") or "issues"),
                    "color": str(c.get("color") or "#f97316"),
                }
                for c in sorted(canonical_class_entries(), key=lambda x: int(x["model_index"]))
            ]
            manual_req_doc = {
                "mode": "orthomosaic_only",
                "asset_path": str(resolved_asset),
                "reflectance_map_path": resolved_refl_str,
                "module_type": mod_type,
                "manual_workspace": True,
            }
            run_id = store.create_run(project_id, "ortho_only", manual_req_doc)
            store.create_job(
                job_id, project_id, run_id, "inference", manual_req_doc,
                message="Manual GeoJSON / Vector workspace ready.",
            )
            asset_id = store.register_asset(
                project_id,
                {
                    "path": str(resolved_asset),
                    "asset_path": str(resolved_asset),
                    "kind": "raster" if info.kind == "raster" else "image",
                    "source_type": "orthomosaic",
                    "width": int(info.width),
                    "height": int(info.height),
                    "crs": info.crs,
                    "transform": list(info.transform) if info.transform else None,
                },
            )
            store.link_run_asset(run_id, asset_id, role="inference_input")
            asset_record["asset_id"] = asset_id
            result_doc = {
                "mode": "orthomosaic_only",
                "module_type": mod_type,
                "reflectance_map_path": resolved_refl_str,
                "asset_count": 1,
                "detection_count": 0,
                "persisted_detection_count": 0,
                "classes": classes_payload,
                "assets": [asset_record],
                "summary": {"detection_count": 0, "class_counts": []},
            }
            store.persist_inference_result(job_id, result_doc)
            result_doc["detections_compacted"] = True
            asset_record.pop("detections", None)
            store.update_job(job_id, status="completed", phase="completed", message="Manual GeoJSON / Vector workspace ready.", result=result_doc)
            return {
                "job_id": job_id,
                "run_id": run_id,
                "asset_id": asset_id,
                "project_id": project_id,
                "asset_path": str(resolved_asset),
                "reflectance_map_path": resolved_refl_str,
                "coordinate_space": coord_space,
            }
        except (StoreError, OSError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/detect/{job_id}/reflectance-map")
    def get_job_reflectance_map(job_id: str) -> dict[str, Any]:
        """Inspect any Thermal Reflectance Map currently linked to a completed inference job."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        req_doc = job.get("request") if isinstance(job.get("request"), dict) else {}
        res_doc = job.get("result") if isinstance(job.get("result"), dict) else {}
        refl = str(res_doc.get("reflectance_map_path") or req_doc.get("reflectance_map_path") or "").strip() or None
        return {
            "job_id": job_id,
            "reflectance_map_path": refl,
            "exists": bool(refl and Path(refl).is_file()),
        }

    @router.post("/api/v1/detect/{job_id}/reflectance-map")
    def attach_job_reflectance_map(job_id: str, request: AttachReflectanceMapRequest) -> dict[str, Any]:
        """Attach or import a calibrated Thermal Reflectance Map onto a completed job and measure Max / Min / Delta-T across active detections."""
        from ..inference_paths import resolve_orthomosaic_or_zip_path
        from ..radiometry import is_mechanical_zero_class, measure_reflectance_map_temperatures

        try:
            job = store.get_job(job_id)
            if job is None or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
                raise HTTPException(status_code=422, detail="Select a completed inference job before attaching a reflectance map.")
            safe_refl = _constrain_hosted_input_path(
                request.reflectance_map_path,
                hosted_data_root=hosted_data_root,
                upload_root=upload_root,
                app_home=app_home,
                label="Reflectance map path",
            )
            resolved_refl = resolve_orthomosaic_or_zip_path(safe_refl)
            res_doc = job.get("result") if isinstance(job.get("result"), dict) else {}
            assets = [a for a in (res_doc.get("assets") or []) if isinstance(a, dict) and not a.get("detail_only")]
            ortho_asset = next((a for a in assets if a.get("coordinate_space") == "georeferenced"), assets[0] if assets else None)
            if ortho_asset is None:
                raise ValueError("This inference job has no primary orthomosaic/image asset.")

            run_id_str = str(job["run_id"])
            all_rows = store.list_detections(run_id_str, limit=50000, include_retired=False, include_excluded=True)
            candidates: list[dict[str, Any]] = []
            for row in all_rows:
                has_raw_temp = (
                    row.get("t_max_c") is not None
                    and not str(row.get("measurement_quality") or "").startswith("reflectance_map_")
                    and not is_mechanical_zero_class(row.get("model_index"), row.get("class_name"))
                )
                if has_raw_temp and not request.overwrite_raw_image_temperatures:
                    continue
                geom = row.get("geometry") if isinstance(row.get("geometry"), dict) else {}
                poly = geom.get("polygon") or row.get("polygon") or []
                if len(poly) >= 3:
                    candidates.append({
                        "id": str(row["id"]),
                        "class_index": row.get("model_index", row.get("class_index")),
                        "class_name": row.get("class_name"),
                        "polygon": poly,
                    })

            measured_patch: dict[str, dict[str, Any]] = {}
            if candidates:
                tm_list = measure_reflectance_map_temperatures(
                    resolved_refl,
                    candidates,
                    ortho_transform=ortho_asset.get("transform"),
                    ortho_crs=ortho_asset.get("crs_wkt") or ortho_asset.get("crs"),
                    ortho_width=int(ortho_asset.get("width") or 0) or None,
                    ortho_height=int(ortho_asset.get("height") or 0) or None,
                )
                for cand, tm in zip(candidates, tm_list):
                    if tm and (tm.get("t_max_c") is not None or tm.get("measurement_state") == "mechanical_zero"):
                        measured_patch[cand["id"]] = dict(tm)

            if candidates and not measured_patch:
                raise ValueError(
                    "The supplied file did not yield calibrated thermal reflectance values (expected float32 °C/K, "
                    "16-bit centi-Kelvin LWIR, FLIR 0.04K, or GDAL scale/offset thermal band — not an 8-bit RGB colour mosaic)."
                )
            saved_res = store.update_detections_temperatures(
                job_id, measured_patch, reflectance_map_path=str(resolved_refl)
            )
            return {
                **saved_res,
                "candidates_evaluated": len(candidates),
                "measured_count": len(measured_patch),
                "preserved_raw_image_count": max(0, len(all_rows) - len(candidates)),
            }
        except HTTPException:
            raise
        except (StoreError, OSError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/detect/{job_id}/save-all")
    def save_all_detections(job_id: str, request: DetectionSaveAllRequest) -> dict[str, Any]:
        """Commit all pending Detect & Review changes (manual boxes -> Reviewed Missed Issues, edits, statuses, notes, exclusions, deletions) with latest-change-wins semantics."""
        from ..annotation import (
            delete_reviewed_exports_bulk,
            delete_reviewed_missed_issue,
            remove_confirmed_positive_feedback_bulk,
            remove_confirmed_positive_feedback_for_detection,
        )

        job = store.get_job_summary(job_id)
        if job is None or job.get("kind") != "inference" or job.get("status") != "completed":
            raise HTTPException(status_code=422, detail="Save All requires a completed inference job.")
        project_id = str(job.get("project_id") or "")
        run_id = str(job.get("run_id") or "")
        allow_training_sync = is_batch_training_feedback_job(job)
        review_output_root = app_home / "reviewed_missed_issues" / project_id
        tp_output_root = app_home / "reviewed_confirmed_positives" / project_id

        latest_by_id: dict[str, Any] = {}
        for item in request.items:
            if item.id in latest_by_id:
                del latest_by_id[item.id]
            latest_by_id[item.id] = item

        # HR-70-SAVE-ALL-FAST-FULL-SEND: Preload current active rows ONCE so full-canvas Save All payloads
        # (including thousands of unchanged boxes alongside user edits) skip no-op DB/disk work cleanly!
        existing_by_id: dict[str, dict[str, Any]] = {}
        if run_id and len(latest_by_id) > 1:
            try:
                for ex_r in store.list_detections(run_id, limit=-1, include_retired=False, include_excluded=True):
                    eid = str(ex_r.get("id") or "")
                    if eid:
                        existing_by_id[eid] = ex_r
            except Exception:
                existing_by_id = {}

        def _same_polygon(poly_a: Any, poly_b: Any) -> bool:
            if not isinstance(poly_a, (list, tuple)) or not isinstance(poly_b, (list, tuple)) or len(poly_a) != len(poly_b):
                return False
            try:
                for pa, pb in zip(poly_a, poly_b):
                    if abs(float(pa[0]) - float(pb[0])) > 1e-3 or abs(float(pa[1]) - float(pb[1])) > 1e-3:
                        return False
                return True
            except (TypeError, ValueError, IndexError):
                return False

        manual_synced = 0
        manual_removed = 0
        geometry_or_class_saved = 0
        review_saved = 0
        exclusions_saved = 0
        deleted_saved = 0
        unchanged_skipped = 0
        results: list[dict[str, Any]] = []

        # Batch-process deleted items in ONE transaction instead of per-ID SQLite opens!
        deleted_items = [(did, it) for did, it in latest_by_id.items() if it.deleted]
        if deleted_items:
            del_man_ids = [did for did, _ in deleted_items if str(did).startswith("man-")]
            del_mod_ids = [did for did, _ in deleted_items if not str(did).startswith("man-")]
            if project_id and del_man_ids:
                r_m_cnt = delete_reviewed_exports_bulk(output_root=review_output_root, annotation_ids=del_man_ids)
                r_tp_cnt = delete_reviewed_exports_bulk(output_root=tp_output_root, annotation_ids=del_man_ids)
                manual_removed += max(r_m_cnt, r_tp_cnt)
            if project_id and del_mod_ids:
                first_ap = next((it.asset_path for _, it in deleted_items if it.asset_path), None)
                remove_confirmed_positive_feedback_bulk(
                    tp_output_root, job_id=job_id, detection_ids=del_mod_ids, asset_path=first_ap
                )
            if len(deleted_items) <= 50:
                try:
                    from ..negative_samples import remove_reviewer_hard_negative_crop
                    for did, _ in deleted_items:
                        remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=did)
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback path in save-all delete", exc_info=True)
            try:
                all_del_ids = [did for did, _ in deleted_items]
                if hasattr(store, "retire_detections_bulk"):
                    store.retire_detections_bulk(job_id, all_del_ids)
                else:
                    for did in all_del_ids:
                        store.retire_detection(job_id, did)
            except StoreError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            deleted_saved += len(deleted_items)
            for did, _ in deleted_items:
                results.append({"id": did, "action": "deleted", "manual": str(did).startswith("man-")})

        for det_id, item in latest_by_id.items():
            if item.deleted:
                continue
            if hosted_data_root is not None:
                try:
                    safe_item_asset = _constrain_hosted_input_path(
                        item.asset_path, hosted_data_root=hosted_data_root,
                        upload_root=upload_root, app_home=app_home, label="Review asset path",
                    )
                    if safe_item_asset and safe_item_asset != item.asset_path:
                        item = item.model_copy(update={"asset_path": safe_item_asset})
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
            is_manual = str(det_id).startswith("man-")
            ex_row = existing_by_id.get(str(det_id))

            if is_manual:
                eff_status = str(item.review_status or "confirmed")
                eff_notes = str(item.notes or "")[:1000]
                if ex_row is not None:
                    ex_excl = bool(ex_row.get("excluded"))
                    ex_st = str(ex_row.get("review_status") or "confirmed")
                    ex_notes = str(ex_row.get("notes") or "")
                    ex_cls = int(ex_row.get("model_index", ex_row.get("class_index", -1)))
                    ex_poly = ((ex_row.get("geometry") or {}).get("polygon") if isinstance(ex_row.get("geometry"), dict) else None) or ex_row.get("polygon")
                    req_excl = bool(item.excluded) if item.excluded is not None else ex_excl
                    if (
                        req_excl == ex_excl
                        and eff_status == ex_st
                        and eff_notes == ex_notes
                        and (item.class_index is None or int(item.class_index) == ex_cls)
                        and (not item.polygon or _same_polygon(item.polygon, ex_poly))
                    ):
                        unchanged_skipped += 1
                        continue
                if item.excluded is True or eff_status == "rejected":
                    if project_id:
                        r_m = delete_reviewed_missed_issue(output_root=review_output_root, annotation_id=det_id)
                        r_tp = delete_reviewed_missed_issue(output_root=tp_output_root, annotation_id=det_id)
                        if r_m or r_tp:
                            manual_removed += 1
                    try:
                        if item.excluded is True:
                            store.set_detection_excluded(det_id, True)
                            exclusions_saved += 1
                        if eff_status:
                            store.review_detection(det_id, {"status": eff_status, "notes": eff_notes})
                            review_saved += 1
                        if allow_training_sync and str(det_id).startswith("man-det-"):
                            from ..negative_samples import sync_reviewer_hard_negative_crop
                            sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=det_id)
                    except StoreError:
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1124")
                    results.append({"id": det_id, "action": "manual_excluded_or_rejected", "manual": True})
                    continue

                if item.class_index is None or not item.polygon or len(item.polygon) != 4:
                    raise HTTPException(status_code=422, detail=f"Manual box {det_id} is missing valid 4-corner OBB geometry or class.")
                saved_manual = save_reviewed_missed_issue(
                    store,
                    app_home,
                    job_id,
                    ReviewedMissedIssueRequest(
                        asset_path=item.asset_path,
                        annotation_id=det_id,
                        class_index=int(item.class_index),
                        polygon=item.polygon,
                        notes=eff_notes,
                        review_status=eff_status,
                    ),
                    export_to_training=allow_training_sync,
                )
                try:
                    association = refresh_detection_module_association(job_id, det_id)
                except Exception:
                    association = None
                manual_synced += 1
                results.append({
                    "id": det_id,
                    "action": "manual_synced",
                    "manual": True,
                    "created": bool(saved_manual.get("created")),
                    "updated": bool(saved_manual.get("updated")),
                    "review_status": eff_status,
                    "sample_count": saved_manual.get("sample_count"),
                    "nearest_raw_images": saved_manual.get("nearest_raw_images"),
                    "raw_image_markers": saved_manual.get("raw_image_markers"),
                    "t_max_c": saved_manual.get("t_max_c"),
                    "t_min_c": saved_manual.get("t_min_c"),
                    "delta_t_c": saved_manual.get("delta_t_c"),
                    "notes": saved_manual.get("notes"),
                    "missed_diagnosis": saved_manual.get("missed_diagnosis"),
                    "module_id": association.get("module_id") if isinstance(association, dict) else None,
                    "module_association": association if isinstance(association, dict) else None,
                })
                continue

            # Diff model detection against preloaded DB state so unchanged boxes skip DB/disk I/O
            need_geom_edit = bool(item.edit_geometry_or_class and item.class_index is not None and item.polygon and len(item.polygon) == 4)
            need_excl_edit = item.excluded is not None
            need_rev_edit = bool(item.edit_review and item.review_status)
            if ex_row is not None:
                ex_cls = int(ex_row.get("model_index", ex_row.get("class_index", -1)))
                ex_poly = ((ex_row.get("geometry") or {}).get("polygon") if isinstance(ex_row.get("geometry"), dict) else None) or ex_row.get("polygon")
                ex_excl = bool(ex_row.get("excluded"))
                ex_st = str(ex_row.get("review_status") or "needs_review")
                ex_notes = str(ex_row.get("notes") or "")
                if need_geom_edit and int(item.class_index) == ex_cls and _same_polygon(item.polygon, ex_poly):
                    need_geom_edit = False
                if need_excl_edit and bool(item.excluded) == ex_excl:
                    need_excl_edit = False
                if need_rev_edit and str(item.review_status) == ex_st and str(item.notes if item.notes is not None else "") == ex_notes:
                    need_rev_edit = False
                if not (need_geom_edit or need_excl_edit or need_rev_edit):
                    unchanged_skipped += 1
                    continue

            item_res: dict[str, Any] = {"id": det_id, "manual": False}
            if need_geom_edit:
                edited = edit_detection_action(
                    store,
                    job_id,
                    det_id,
                    DetectionEditRequest(
                        asset_path=item.asset_path,
                        class_index=int(item.class_index),
                        polygon=item.polygon,
                    ),
                    refresh_detection_module_association,
                )
                geometry_or_class_saved += 1
                item_res["edited"] = True
                item_res["polygon"] = edited.get("polygon")
                item_res["class_index"] = edited.get("class_index")
                item_res["class_id"] = edited.get("class_id")
                item_res["class_name"] = edited.get("class_name")
                item_res["class_display_name"] = edited.get("class_display_name")
                for tk in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality", "nearest_raw_images", "raw_image_markers"):
                    if tk in edited:
                        item_res[tk] = edited[tk]
                if "module_id" in edited:
                    item_res["module_id"] = edited["module_id"]
                if "module_association" in edited:
                    item_res["module_association"] = edited["module_association"]

            if need_excl_edit:
                try:
                    excl_res = store.set_detection_excluded(det_id, bool(item.excluded))
                    exclusions_saved += 1
                    item_res["excluded"] = bool(excl_res.get("excluded"))
                    if allow_training_sync:
                        from ..negative_samples import remove_reviewer_hard_negative_crop, sync_reviewer_hard_negative_crop
                        if bool(item.excluded):
                            if project_id:
                                remove_confirmed_positive_feedback_for_detection(
                                    tp_output_root, job_id=job_id, detection_id=det_id, asset_path=item.asset_path
                                )
                            sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=det_id)
                        elif str(item.review_status or "") != "rejected":
                            remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=det_id)
                except StoreError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc

            if need_rev_edit:
                try:
                    rev_res = store.review_detection(
                        det_id,
                        {"status": item.review_status, "notes": str(item.notes if item.notes is not None else "")},
                    )
                    review_saved += 1
                    item_res["review_status"] = rev_res.get("status")
                    item_res["notes"] = rev_res.get("notes")
                    if allow_training_sync:
                        from ..negative_samples import remove_reviewer_hard_negative_crop, sync_reviewer_hard_negative_crop
                        if item.review_status == "rejected":
                            if project_id:
                                remove_confirmed_positive_feedback_for_detection(
                                    tp_output_root, job_id=job_id, detection_id=det_id, asset_path=item.asset_path
                                )
                            sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=det_id)
                        elif item.review_status in {"confirmed", "needs_review"} and not item.excluded:
                            remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=det_id)
                except StoreError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc

            if allow_training_sync and not item.excluded and str(item_res.get("review_status") or item.review_status or "") == "confirmed":
                try:
                    from ..annotation import sync_confirmed_positive_feedback_for_detection
                    tp_synced = sync_confirmed_positive_feedback_for_detection(
                        store=store, app_home=app_home, job_id=job_id, detection_id=det_id, asset_path=item.asset_path
                    )
                    if tp_synced:
                        item_res["confirmed_positive_synced"] = True
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback path at line 1242", exc_info=True)

            results.append(item_res)

        latest_active_count = _sync_job_latest_detection_summary(job_id)
        return {
            "status": "saved",
            "job_id": job_id,
            "active_detection_count": latest_active_count,
            "processed_count": len(latest_by_id),
            "manual_synced_to_reviewed_missed_issues": manual_synced,
            "manual_removed_from_reviewed_missed_issues": manual_removed,
            "geometry_or_class_saved": geometry_or_class_saved,
            "review_decisions_saved": review_saved,
            "exclusions_saved": exclusions_saved,
            "deleted_saved": deleted_saved,
            "unchanged_skipped": unchanged_skipped,
            "results": results,
        }


    @router.post("/api/v1/detect/{job_id}/detections/bulk-review")
    def bulk_review_detections_route(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist bulk confirm / reject / needs_review + exclusion for arbitrary selection counts (supports QGIS Select All [S])."""
        job = store.get_job_summary(job_id)
        if job is None or job.get("kind") != "inference" or not job.get("run_id"):
            raise HTTPException(status_code=404, detail="Inference job not found.")
        raw_ids = (payload or {}).get("detection_ids") or []
        if not isinstance(raw_ids, list) or not raw_ids or len(raw_ids) > 50000:
            raise HTTPException(status_code=422, detail="Provide between 1 and 50,000 detection_ids.")
        status_val = str((payload or {}).get("status") or "confirmed").strip().casefold()
        if status_val not in {"confirmed", "rejected", "needs_review"}:
            raise HTTPException(status_code=422, detail="status must be confirmed, rejected, or needs_review.")
        excluded_val = bool((payload or {}).get("excluded", status_val == "rejected"))
        notes_val = str((payload or {}).get("notes") or "").strip()[:1000]
        project_id = str(job.get("project_id") or "")
        bulk_res = store.bulk_review_detections(
            job_id,
            [str(x or "").strip() for x in raw_ids],
            status=status_val,
            excluded=excluded_val,
            notes=notes_val,
        )
        updated_ids = bulk_res["updated_ids"]
        updated = int(bulk_res["updated_count"])
        skipped = int(bulk_res["skipped_count"])
        if updated_ids and project_id and is_batch_training_feedback_job(job):
            if excluded_val or status_val == "rejected":
                try:
                    from ..annotation import remove_confirmed_positive_feedback_bulk
                    remove_confirmed_positive_feedback_bulk(
                        app_home / "reviewed_confirmed_positives" / project_id,
                        job_id=job_id,
                        detection_ids=updated_ids,
                    )
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal bulk TP removal skip in bulk-review", exc_info=True)
            elif status_val == "confirmed" and not excluded_val and len(updated_ids) <= 250:
                try:
                    from ..annotation import sync_confirmed_positive_feedback_for_detection
                    for did in updated_ids:
                        sync_confirmed_positive_feedback_for_detection(
                            store=store, app_home=app_home, job_id=job_id, detection_id=did
                        )
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal TP sync skip in bulk-review", exc_info=True)
        latest_active_count = _sync_job_latest_detection_summary(job_id)
        return {
            "job_id": job_id,
            "status": status_val,
            "excluded": excluded_val,
            "updated_count": updated,
            "skipped_count": skipped,
            "active_detection_count": latest_active_count,
        }


    def _batches_dir(project_id: str) -> Path:
        bdir = app_home / "projects" / str(project_id) / "batches"
        bdir.mkdir(parents=True, exist_ok=True)
        return bdir

    def _write_batch_manifest(project_id: str, manifest: dict[str, Any]) -> None:
        bdir = _batches_dir(project_id)
        bid = str(manifest["batch_id"])
        target = bdir / f"{bid}.json"
        from ..core.filesystem import atomic_write_json
        atomic_write_json(target, manifest, indent=2, ensure_ascii=False, mode=0o644)

    def _find_batch_manifest(batch_id: str) -> tuple[str, dict[str, Any]] | None:
        if not re.fullmatch(r"batch-[A-Za-z0-9_-]{4,40}", str(batch_id or "")):
            return None
        proj_root = app_home / "projects"
        if not proj_root.is_dir():
            return None
        for pdir in proj_root.iterdir():
            if not pdir.is_dir():
                continue
            cand = pdir / "batches" / f"{batch_id}.json"
            if cand.is_file() and not is_link_or_reparse_point(cand):
                try:
                    return pdir.name, json.loads(cand.read_text(encoding="utf-8"))
                except Exception:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/detection_actions.py:1559", exc_info=True)
                    continue
        return None

    def _resolve_default_weights_path(module_type=None) -> str | None:
        from ..model_selection import choose_best_yolo_model
        from ..config import load_class_map
        proj = store.ensure_default_project()
        best = choose_best_yolo_model(store, proj["id"], module_type=module_type, class_hash=load_class_map().hash,
            allowed_roots=(hosted_data_root, app_home / "models") if hosted_data_root is not None else ())
        if best:
            return best["weights_path"]
        if ui_state is not None:
            try:
                uvals = ui_state.get() or {}
                saved_w = str(uvals.get("weightsPath") or uvals.get("p.weightsPath") or "").strip()
                if saved_w:
                    cp = Path(saved_w).expanduser()
                    if not is_link_or_reparse_point(cp) and cp.is_file() and cp.suffix.lower() in {".pt", ".onnx"}:
                        return str(cp.resolve())
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 1360", exc_info=True)
        try:
            proj = store.ensure_default_project()
            models = store.list_project_records(proj["id"], "models")
            for m in sorted(models, key=lambda x: str(x.get("created_at") or ""), reverse=True):
                rp = str(m.get("weights_path") or "").strip()
                if rp:
                    cp = Path(rp).expanduser()
                    if not is_link_or_reparse_point(cp) and cp.is_file() and cp.suffix.lower() in {".pt", ".onnx"}:
                        return str(cp.resolve())
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 1371", exc_info=True)
        if settings is not None:
            try:
                wf_raw = str(((settings.get() or {}).get("PATHS") or {}).get("WeightsFolder") or "").strip()
                if wf_raw:
                    wfd = Path(wf_raw).expanduser()
                    if hosted_data_root is not None:
                        wfd = resolve_within_root(hosted_data_root, wfd, label="WeightsFolder", must_exist=False)
                    if not is_link_or_reparse_point(wfd) and wfd.is_dir():
                        cands = sorted(
                            (p for p in wfd.iterdir() if not is_link_or_reparse_point(p) and p.is_file() and p.suffix.lower() in {".pt", ".onnx"}),
                            key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                            reverse=True,
                        )
                        if cands:
                            return str(cands[0].resolve())
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 1388", exc_info=True)
        return None

    def _hydrate_batch_status(manifest: dict[str, Any], *, nudge_pump: bool = True) -> dict[str, Any]:
        sites_in = list(manifest.get("sites") or [])
        hydrated_sites: list[dict[str, Any]] = []
        queued_n = 0
        running_n = 0
        completed_n = 0
        skipped_done_n = 0
        failed_n = 0
        cancelled_n = 0
        total_det = 0
        total_matched = 0
        total_missed = 0
        active_site_idx: int | None = None
        active_site_msg = ""
        last_completed_job_id: str | None = None

        # HR-91-BATCH-HYDRATE-N1: Fetch all batch site statuses in 1 lightweight SQLite query
        # instead of 2*N SQLite opens + full detection polygon rehydration on every 1.5s poll.
        all_jids = [str(s.get("job_id") or "") for s in sites_in if s.get("job_id")]
        jobs_by_id = (
            store.get_jobs_batch_summary(all_jids)
            if (all_jids and hasattr(store, "get_jobs_batch_summary"))
            else {}
        )
        for idx, s in enumerate(sites_in):
            jid = str(s.get("job_id") or "")
            jdoc = (jobs_by_id.get(jid) if jobs_by_id else (store.get_job(jid) if jid else None)) or {}
            jst = str(jdoc.get("status") or s.get("status") or "queued").lower()
            jphase = str(jdoc.get("phase") or "")
            pr = jdoc.get("progress") if isinstance(jdoc.get("progress"), dict) else {}
            res_doc = jdoc.get("result") if isinstance(jdoc.get("result"), dict) else {}
            err_doc = jdoc.get("error")
            err_msg = (
                str(err_doc.get("message") or err_doc.get("type") or "")
                if isinstance(err_doc, dict)
                else (str(err_doc) if err_doc else "")
            ) or None

            cmp_sum = res_doc.get("batch_geojson_compare_summary") if isinstance(res_doc.get("batch_geojson_compare_summary"), dict) else {}
            cmp_err = res_doc.get("batch_geojson_compare_error")
            if cmp_err and not err_msg:
                err_msg = f"GeoJSON compare warning: {cmp_err}"

            det_count = res_doc.get("detection_count")
            if det_count is None and jdoc.get("run_id") and jst == "completed":
                try:
                    det_count = (
                        store.count_active_detections(str(jdoc["run_id"]), include_excluded=False)
                        if hasattr(store, "count_active_detections")
                        else len(store.list_detections(str(jdoc["run_id"]), include_retired=False, include_excluded=False))
                    )
                except Exception:
                    det_count = 0
            matched_count = cmp_sum.get("matched_count")
            missed_count = cmp_sum.get("imported_missed_count")

            status_msg = None
            if jst == "running":
                running_n += 1
                base_m = str(pr.get("message") or jdoc.get("message") or jphase or "Running inference")
                tile_tot = pr.get("tile_total")
                status_msg = f"{base_m} · tile {pr.get('tile_current') or 0}/{tile_tot}" if tile_tot else base_m
                if active_site_idx is None:
                    active_site_idx = idx
                    active_site_msg = f"[Site {idx + 1}/{len(sites_in)}] {s.get('tif_name') or s.get('site_label')}: {status_msg}"
            elif jst == "queued":
                queued_n += 1
                status_msg = "Queued for GPU worker"
            elif jst == "completed":
                completed_n += 1
                if bool(s.get("skipped_already_done")):
                    skipped_done_n += 1
                    status_msg = "Skipped — already completed with same issues"
                last_completed_job_id = jid or last_completed_job_id
                total_det += int(det_count or 0)
                total_matched += int(matched_count or 0)
                total_missed += int(missed_count or 0)
            elif jst in {"cancelled", "interrupted"}:
                cancelled_n += 1
            else:
                failed_n += 1

            hydrated_sites.append({
                "site_index": idx + 1,
                "site_label": s.get("site_label") or s.get("tif_name") or f"Site {idx + 1}",
                "tif_path": s.get("tif_path"),
                "tif_name": s.get("tif_name"),
                "geojson_path": s.get("geojson_path"),
                "geojson_name": s.get("geojson_name"),
                "reflectance_map_path": s.get("reflectance_map_path"),
                "module_type": s.get("module_type"),
                "master_geojson": bool(s.get("master_geojson")),
                "job_id": jid or None,
                "run_id": jdoc.get("run_id") or s.get("run_id"),
                "status": jst,
                "skipped_already_done": bool(s.get("skipped_already_done") and jst == "completed"),
                "phase": jphase or None,
                "status_message": status_msg,
                "app_version": res_doc.get("app_version") or None,
                "detections": int(det_count) if det_count is not None and jst == "completed" else None,
                "strict_detection_metrics": cmp_sum.get("strict_detection_metrics") if jst == "completed" else None,
                "stage_detection_metrics": cmp_sum.get("stage_detection_metrics") if jst == "completed" else None,
                "yoloe_pass2_summary": res_doc.get("yoloe_pass2_summary"),
                "vlm_review_summary": res_doc.get("vlm_review_summary"),
                "vlm_recovery_summary": res_doc.get("vlm_recovery_summary"),
                "recovery_verification": res_doc.get("recovery_verification"),
                "macro_proposals": (res_doc.get("macro_recovery") or {}).get("proposal_count"),
                "matched": int(matched_count) if matched_count is not None and jst == "completed" else (0 if jst == "completed" and s.get("geojson_path") else None),
                "missed": int(missed_count) if missed_count is not None and jst == "completed" else (0 if jst == "completed" and s.get("geojson_path") else None),
                "error": err_msg if jst in {"failed", "interrupted"} or cmp_err else None,
            })

        if nudge_pump and queued_n > 0 and running_n == 0 and inference_dispatch_mode != "external" and callable(pump_inference_queue):
            try:
                pump_inference_queue()
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 1482", exc_info=True)

        is_active = (queued_n + running_n) > 0
        skip_note = f" ({skipped_done_n} already done, skipped)" if skipped_done_n else ""
        if is_active:
            agg_status = "running"
            summary_line = active_site_msg or f"Queued {queued_n} new site(s) on GPU inference worker ({completed_n}/{len(sites_in)} completed{skip_note})…"
        elif completed_n == 0 and cancelled_n > 0 and failed_n == 0:
            agg_status = "cancelled"
            summary_line = f"Batch cancelled ({cancelled_n}/{len(sites_in)} site(s) cancelled)."
        elif completed_n == 0 and failed_n > 0:
            agg_status = "failed"
            summary_line = f"Batch failed ({failed_n}/{len(sites_in)} site(s) failed)."
        elif skipped_done_n == len(sites_in) and len(sites_in) > 0:
            agg_status = "completed"
            summary_line = (
                f"All {len(sites_in)} site(s) already completed with identical issues — skipped detection · "
                f"{total_det} detected · {total_matched} matched · +{total_missed} missed."
            )
        else:
            agg_status = "completed"
            summary_line = (
                f"Batch complete: {completed_n}/{len(sites_in)} site(s){skip_note} · "
                f"{total_det} detected · {total_matched} matched · +{total_missed} missed auto-added"
                + (f" · {cancelled_n} cancelled" if cancelled_n else "")
                + (f" · {failed_n} failed" if failed_n else "")
                + "."
            )

        classwise_summary: list[dict[str, Any]] = []
        completed_run_to_site = {
            str(st_item["run_id"]): st_item
            for st_item in hydrated_sites
            if st_item.get("status") == "completed" and st_item.get("run_id")
        }
        if completed_run_to_site and hasattr(store, "get_multi_run_classwise_summary"):
            try:
                from ..config import inference_display_name, load_class_map
                cmap_b = load_class_map()
                agg = store.get_multi_run_classwise_summary(list(completed_run_to_site.keys()))
                by_run_map = agg.get("by_run") or {}
                for rid_k, st_item in completed_run_to_site.items():
                    site_cls_rows = []
                    for c_row in by_run_map.get(rid_k) or []:
                        c_info = cmap_b.model_by_index.get(int(c_row["model_index"])) or {}
                        site_cls_rows.append({
                            **c_row,
                            "class_name": str(c_info.get("name") or f"class_{c_row['model_index']}"),
                            "class_display_name": inference_display_name(c_info) if c_info else f"Class {c_row['model_index']}",
                            "color": str(c_info.get("color") or "#f97316"),
                        })
                    st_item["class_counts"] = site_cls_rows
                for c_agg in agg.get("class_counts") or []:
                    midx = int(c_agg["model_index"])
                    c_info = cmap_b.model_by_index.get(midx) or {}
                    site_entries = []
                    for r_entry in c_agg.get("runs") or []:
                        st_ref = completed_run_to_site.get(str(r_entry["run_id"]))
                        if not st_ref:
                            continue
                        site_entries.append({
                            "site_index": st_ref["site_index"],
                            "site_label": st_ref["site_label"],
                            "tif_name": st_ref.get("tif_name") or st_ref["site_label"],
                            "job_id": st_ref.get("job_id"),
                            "run_id": st_ref.get("run_id"),
                            "count": int(r_entry["count"]),
                            "confirmed_count": int(r_entry.get("confirmed_count") or 0),
                            "needs_review_count": int(r_entry.get("needs_review_count") or 0),
                            "rejected_count": int(r_entry.get("rejected_count") or 0),
                            "avg_confidence": r_entry.get("avg_confidence"),
                        })
                    classwise_summary.append({
                        "model_index": midx,
                        "class_id": int(c_agg["class_id"]),
                        "class_name": str(c_info.get("name") or f"class_{midx}"),
                        "class_display_name": inference_display_name(c_info) if c_info else f"Class {midx}",
                        "color": str(c_info.get("color") or "#f97316"),
                        "count": int(c_agg["count"]),
                        "site_count": len(site_entries),
                        "confirmed_count": int(c_agg.get("confirmed_count") or 0),
                        "needs_review_count": int(c_agg.get("needs_review_count") or 0),
                        "rejected_count": int(c_agg.get("rejected_count") or 0),
                        "min_confidence": c_agg.get("min_confidence"),
                        "avg_confidence": c_agg.get("avg_confidence"),
                        "max_confidence": c_agg.get("max_confidence"),
                        "confidence_buckets": c_agg.get("confidence_buckets") or {},
                        "sites": site_entries,
                    })
            except Exception:
                logging.getLogger(__name__).debug("Batch classwise rollup skipped safely", exc_info=True)

        from ..detection_metrics import aggregate_site_detection_metrics
        try:
            accuracy_report = aggregate_site_detection_metrics(hydrated_sites)
        except (ValueError, TypeError, KeyError):
            logging.getLogger(__name__).exception("Invalid historical spatial metrics; report unavailable")
            accuracy_report = {"scored_sites": 0, "error": "Historical metrics invalid"}
        return {
            "batch_id": manifest["batch_id"],
            "status": agg_status,
            "active": is_active,
            "worker_mode": "external_polling" if inference_dispatch_mode == "external" else "persistent_headless",
            "source_root": manifest.get("source_root"),
            "started_utc": manifest.get("started_utc"),
            "stop_requested": manifest.get("stop_requested"),
            "total_sites": len(sites_in),
            "queued_sites": queued_n,
            "running_sites": running_n,
            "completed_sites": completed_n,
            "skipped_already_done_sites": skipped_done_n,
            "failed_sites": failed_n,
            "cancelled_sites": cancelled_n,
            "total_detections": total_det,
            "total_matched": total_matched,
            "total_missed_added": total_missed,
            "last_completed_job_id": last_completed_job_id,
            "summary_message": summary_line,
            "classwise_summary": classwise_summary,
            "accuracy_report": accuracy_report,
            "sites": hydrated_sites,
            "result": {"sites": hydrated_sites, "classwise_summary": classwise_summary},
        }

    @router.post("/api/v1/detect/batch-folder-job", status_code=202)
    def start_server_batch_folder_job(payload: dict[str, Any]) -> dict[str, Any]:
        """Enqueue all discovered batch folder sites as durable SQLite inference jobs drained by thermoai.inference_worker."""
        from ..batch_detect_compare import BatchDetectCompareError, discover_batch_detect_pairs
        from ..config import load_class_map
        from ..gsd import compare_gsd, estimate_raster_gsd
        from ..module_types import module_type_warning, normalize_module_type
        from ..schemas import DetectRequest

        body = payload or {}
        raw_root = str(body.get("source_root") or "").strip()
        if not raw_root:
            raise HTTPException(status_code=422, detail="source_root is required.")
        safe_root = raw_root
        if hosted_data_root is not None:
            try:
                safe_root = _constrain_hosted_input_path(
                    raw_root, hosted_data_root=hosted_data_root, upload_root=upload_root,
                    app_home=app_home, label="Batch detection folder",
                ) or raw_root
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        raw_master = str(body.get("master_geojson_path") or "").strip() or None
        if raw_master and hosted_data_root is not None:
            try:
                raw_master = _constrain_hosted_input_path(
                    raw_master, hosted_data_root=hosted_data_root, upload_root=upload_root,
                    app_home=app_home, label="Master GeoJSON",
                ) or raw_master
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc

        resolved_w_str = str(body.get("weights_path") or "").strip() or _resolve_default_weights_path(body.get("module_type"))
        if not resolved_w_str:
            raise HTTPException(status_code=422, detail="Select or upload a trained YOLO26-OBB .pt or .onnx model in Run Setup first.")
        wp = Path(resolved_w_str).expanduser()
        if hosted_data_root is not None:
            try:
                w_root = app_home / "models" if wp.is_absolute() and wp.is_relative_to(app_home / "models") else hosted_data_root
                reject_linked_path_components(app_home if w_root != hosted_data_root else w_root, wp, label="Model checkpoint")
                wp = resolve_within_root(w_root, wp, label="Model checkpoint", must_exist=True)
            except (OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail=f"Model checkpoint unavailable: {exc}") from exc
        if is_link_or_reparse_point(wp) or not wp.is_file() or wp.suffix.lower() not in {".pt", ".onnx"}:
            raise HTTPException(status_code=422, detail=f"Valid .pt or .onnx model weights not found: {wp}")
        wp_resolved = wp.resolve()
        model_format = wp_resolved.suffix.lower()

        raw_sel_list = body.get("selected_tif_paths")
        safe_batch_sels: list[str] | None = None
        if isinstance(raw_sel_list, list) and raw_sel_list:
            safe_batch_sels = []
            for sp in raw_sel_list:
                if not str(sp).strip():
                    continue
                if hosted_data_root is not None:
                    try:
                        safe_batch_sels.append(
                            _constrain_hosted_input_path(
                                str(sp), hosted_data_root=hosted_data_root, upload_root=upload_root,
                                app_home=app_home, label="Selected batch orthomosaic",
                            ) or str(sp)
                        )
                    except ValueError as exc:
                        raise HTTPException(status_code=403, detail=str(exc)) from exc
                else:
                    safe_batch_sels.append(str(sp))
        try:
            disc = discover_batch_detect_pairs(
                safe_root,
                default_module_type=body.get("module_type"),
                master_geojson_path=raw_master,
                selected_tif_paths=safe_batch_sels,
            )
        except (BatchDetectCompareError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        pairs = list(disc.get("pairs") or [])
        if not pairs:
            raise HTTPException(status_code=422, detail="No orthomosaic sites found in the selected batch folder.")

        project = store.ensure_default_project()
        project_id = str(project["id"])
        cmap = load_class_map()
        model_id = store.register_model_version(
            project_id,
            wp_resolved.stem,
            wp_resolved,
            framework=("onnxruntime-yolo26-obb" if model_format == ".onnx" else "ultralytics-yolo26-obb"),
            variant=None,
            taxonomy_profile="unverified",
            class_map_sha256=None,
            metadata={
                "role": "inference_checkpoint",
                "format": model_format.lstrip("."),
                "class_count": len(cmap.model_by_index),
                "taxonomy_validation": "pending_worker_validation",
            },
        )
        stored_model = store.get_model_version(model_id) or {}
        stored_meta = stored_model.get("metadata") if isinstance(stored_model.get("metadata"), dict) else {}
        training_gsd = stored_meta.get("training_gsd")

        batch_id = f"batch-{uuid.uuid4().hex[:10]}"
        auto_add_missed = bool(body.get("auto_add_missed", True))
        skip_completed_same_issues = bool(body.get("skip_completed_same_issues", True))
        req_geojson_crs = str(body.get("geojson_crs") or "").strip() or None
        completed_by_asset = (
            store.list_completed_batch_jobs_by_asset(project_id)
            if (skip_completed_same_issues and hasattr(store, "list_completed_batch_jobs_by_asset"))
            else {}
        )
        manifest_sites: list[dict[str, Any]] = []
        enqueued_new_count = 0

        for idx, pair in enumerate(pairs):
            site_mod = normalize_module_type(
                str(pair.get("module_type") or body.get("module_type") or "crystalline_silicon"),
                allow_mixed=True,
            )
            norm_pair_tif = str(Path(str(pair["tif_path"])).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
            det_req = DetectRequest(
                mode="orthomosaic_only",
                module_type=site_mod,
                asset_path=str(pair["tif_path"]),
                reflectance_map_path=pair.get("reflectance_map_path") or None,
                weights_path=str(wp_resolved),
                conf=float(body.get("conf") if body.get("conf") is not None else 0.25),
                iou=float(body.get("iou") if body.get("iou") is not None else 0.45),
                class_agnostic_nms=bool(body.get("class_agnostic_nms", True)),
                consolidate_technology_classes=bool(body.get("consolidate_technology_classes", True)),
                filter_untrained_classes=bool(body.get("filter_untrained_classes", True)),
                model_classes=body.get("model_classes"),
                force_grayscale=bool(body.get("force_grayscale", False)),
                thermal_contrast_method=str(body.get("thermal_contrast_method") or "none"),
                thermal_contrast_tables_only=bool(body.get("thermal_contrast_tables_only", False)),
                thermal_contrast_normalization=str(body.get("thermal_contrast_method") or "none") != "none",
                tile_profile=body.get("tile_profile") or None,
                overlap_pct=float(body["overlap_pct"]) if body.get("overlap_pct") not in (None, "") else None,
                hybrid_missed_defect_pipeline=bool(body.get("hybrid_missed_defect_pipeline", False)),
                pass2_conf_floor=float(body.get("pass2_conf_floor") or 0.12),
                pass2_min_delta_t_c=float(body.get("pass2_min_delta_t_c") or 2.5),
                hybrid_in_memory_loader=(
                    bool(body["hybrid_in_memory_loader"]) if body.get("hybrid_in_memory_loader") is not None else True
                ),
                hybrid_max_ram_mb=(
                    int(body["hybrid_max_ram_mb"]) if body.get("hybrid_max_ram_mb") not in (None, "") else None
                ),
                fast_batch_export=(
                    bool(body["fast_batch_export"]) if body.get("fast_batch_export") is not None else True
                ),
                create_export_zip=(
                    bool(body["create_export_zip"]) if body.get("create_export_zip") is not None else None
                ),
                enable_yoloe_pass2=(
                    bool(body["enable_yoloe_pass2"])
                    if "enable_yoloe_pass2" in body and body.get("enable_yoloe_pass2") is not None
                    else bool((settings.get().get("DETECTION") or {}).get("AutoYoloePass2", True))
                ),
                yoloe_weights_path=(
                    str(body.get("yoloe_weights_path") or body.get("yoloe_checkpoint") or "").strip() or None
                ),
                enable_legacy_heuristic_pass2=bool(body.get("enable_legacy_heuristic_pass2", False)),
                auto_vlm_review=bool(body.get("auto_vlm_review", True)),
                auto_vlm_gate_mode=str(body.get("auto_vlm_gate_mode") or "smart").strip().lower(),
                auto_vlm_min_apply_conf=max(
                    0.50,
                    min(1.0, float(body.get("auto_vlm_min_apply_conf") if body.get("auto_vlm_min_apply_conf") not in (None, "") else 0.80)),
                ),
            )
            comparison = {
                "auto_add_missed": bool(auto_add_missed and pair.get("geojson_path")),
                "geojson_path": pair.get("geojson_path"),
                "master_geojson": bool(pair.get("master_geojson")),
                "geojson_crs": req_geojson_crs,
                # HR-60-SAME-CLS: Default strict same-class GeoJSON comparison to True across batch queue submissions.
                "match_same_class_only": bool(body.get("match_same_class_only", True)),
                "include_layout_features": bool(body.get("include_layout_features", False)),
                "review_geojson_only": bool(body.get("review_geojson_only", True)),
                "reward_matched_positives": bool(body.get("reward_matched_positives", True)),
                "penalize_unmatched_false_positives": bool(body.get("penalize_unmatched_false_positives", False)),
                "exclude_hotspots_from_2x_weight": bool(body.get("exclude_hotspots_from_2x_weight", True)),
            }
            reuse_key = _batch_reuse_key(stored_model.get("sha256"), det_req, comparison, cmap.hash)
            cur_issues_sha: str | None = None
            matched_prior: dict[str, Any] | None = None
            # HR-90-BATCH-SUBMIT-FAST-REUSE: Filter prior runs by reuse_key FIRST so we never
            # open GeoTIFFs or clip/hash Master GeoJSONs synchronously on the HTTP thread when
            # no completed run matches the current model/settings/taxonomy.
            matching_reuse_cands = (
                [
                    cand
                    for cand in (completed_by_asset.get(norm_pair_tif) or [])
                    if reuse_key and cand.get("batch_reuse_key") == reuse_key
                ]
                if (skip_completed_same_issues and norm_pair_tif in completed_by_asset)
                else []
            )
            if matching_reuse_cands:
                raw_geo_str = str(pair.get("geojson_path") or "").strip()
                want_compare = bool(auto_add_missed and raw_geo_str)
                if want_compare:
                    try:
                        from ..batch_detect_compare import _filter_geojson_to_raster_bounds
                        from ..missed_geojson_import import compute_geojson_issues_sha256
                        raw_geo_p = Path(raw_geo_str)
                        tif_p = Path(str(pair["tif_path"]))
                        eff_geo_p = (
                            _filter_geojson_to_raster_bounds(
                                raw_geo_p,
                                tif_p,
                                app_home / "cache" / "batch_detect",
                                geojson_crs=req_geojson_crs,
                            )
                            if bool(pair.get("master_geojson"))
                            else raw_geo_p
                        )
                        if eff_geo_p is not None and Path(eff_geo_p).is_file():
                            cur_issues_sha = compute_geojson_issues_sha256(geojson_path=eff_geo_p)
                    except Exception:
                        logging.getLogger(__name__).debug("Skip-if-done issues hash check failed; will re-run site", exc_info=True)
                        cur_issues_sha = None
                expected_tag = (
                    hashlib.sha256(f"{norm_pair_tif}|{cur_issues_sha}".encode("utf-8")).hexdigest()[:10]
                    if cur_issues_sha
                    else hashlib.sha256(norm_pair_tif.encode("utf-8")).hexdigest()[:10]
                )
                for cand in matching_reuse_cands:
                    cand_sha = str(cand.get("issues_sha256") or "").strip().lower()
                    cand_zip = str(cand.get("storage_name") or "")
                    if want_compare:
                        if not cur_issues_sha:
                            continue
                        if cand_sha == cur_issues_sha or (not cand_sha and f"_{expected_tag}_batch_detections.zip" in cand_zip):
                            matched_prior = cand
                            break
                    else:
                        if not cand.get("has_geojson") and not cand_sha:
                            matched_prior = cand
                            break
            if matched_prior is not None:
                manifest_sites.append({
                    "site_index": idx + 1,
                    "site_label": pair.get("site_label") or pair.get("tif_name") or f"Site {idx + 1}",
                    "tif_path": pair.get("tif_path"),
                    "tif_name": pair.get("tif_name"),
                    "geojson_path": pair.get("geojson_path"),
                    "geojson_name": pair.get("geojson_name"),
                    "reflectance_map_path": pair.get("reflectance_map_path"),
                    "module_type": site_mod,
                    "master_geojson": bool(pair.get("master_geojson")),
                    "job_id": str(matched_prior["job_id"]),
                    "run_id": str(matched_prior["run_id"]),
                    "skipped_already_done": True,
                })
                continue
            # HR-63-BATCH-PERF: Avoid opening 100 GeoTIFF headers synchronously on the HTTP thread when training_gsd is unset.
            input_gsd = estimate_raster_gsd(det_req.asset_path) if (det_req.asset_path and training_gsd is not None) else None
            gsd_cmp = compare_gsd(input_gsd, training_gsd, threshold_factor=2.0)
            run_cfg = {
                **det_req.model_dump(),
                "model_format": model_format.lstrip("."),
                "module_type_warning": module_type_warning(site_mod),
                "gsd_comparison": gsd_cmp,
                "taxonomy_profile": cmap.profile,
                "class_map_sha256": cmap.hash,
                "class_count": len(cmap.model_by_index),
                "detection_priority": "single_source",
                "batch_id": batch_id,
                "batch_site_index": idx + 1,
                "batch_total_sites": len(pairs),
                "batch_site_label": pair.get("site_label") or pair.get("tif_name") or f"Site {idx + 1}",
                "batch_geojson_compare": {**comparison, "issues_sha256": cur_issues_sha},
                "batch_reuse_key": reuse_key,
            }
            candidate_jid = uuid.uuid4().hex
            enq_jid, enq_rid, _dup = store.enqueue_hosted_inference_job(
                candidate_jid, project_id, "ortho_only", model_id, run_cfg
            )
            enqueued_new_count += 1
            manifest_sites.append({
                "site_index": idx + 1,
                "site_label": pair.get("site_label") or pair.get("tif_name") or f"Site {idx + 1}",
                "tif_path": pair.get("tif_path"),
                "tif_name": pair.get("tif_name"),
                "geojson_path": pair.get("geojson_path"),
                "geojson_name": pair.get("geojson_name"),
                "reflectance_map_path": pair.get("reflectance_map_path"),
                "module_type": site_mod,
                "master_geojson": bool(pair.get("master_geojson")),
                "job_id": enq_jid,
                "run_id": enq_rid,
            })

        manifest_doc: dict[str, Any] = {
            "batch_id": batch_id,
            "project_id": project_id,
            "source_root": disc["source_root"],
            "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "stop_requested": None,
            "sites": manifest_sites,
        }
        _write_batch_manifest(project_id, manifest_doc)
        if ui_state is not None:
            try:
                # UIStateStore requires string values; reset cleared flag whenever a new batch starts.
                ui_state.update({"activeBatchId": str(batch_id), "batchQueueCleared": "false"})
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback updating activeBatchId", exc_info=True)
        feedback_dedup = {"missed_removed": 0, "confirmed_removed": 0}
        try:
            from ..annotation import deduplicate_reviewed_feedback_keep_latest
            m_dd = deduplicate_reviewed_feedback_keep_latest(app_home / "reviewed_missed_issues" / project_id)
            c_dd = deduplicate_reviewed_feedback_keep_latest(app_home / "reviewed_confirmed_positives" / project_id)
            feedback_dedup = {
                "missed_removed": int(m_dd.get("removed", 0)),
                "confirmed_removed": int(c_dd.get("removed", 0)),
            }
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal keep-latest feedback dedup skipped on batch start", exc_info=True)

        if enqueued_new_count > 0 and inference_dispatch_mode != "external" and callable(pump_inference_queue):
            try:
                pump_inference_queue()
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 1702", exc_info=True)

        hydrated = _hydrate_batch_status(manifest_doc, nudge_pump=False)
        return {
            **hydrated,
            "feedback_dedup": feedback_dedup,
            "status_url": f"/api/v1/detect/batch-folder-job/{batch_id}/status",
        }

    @router.get("/api/v1/detect/batch-folder-job/active")
    def get_active_or_latest_batch_folder_job() -> dict[str, Any]:
        """Return the currently running (or most recent) persistent Batch Folder manifest so browser refreshes reconnect seamlessly."""
        saved_bid = ""
        queue_was_cleared = False
        if ui_state is not None:
            try:
                ui_doc = ui_state.get() or {}
                saved_bid = str(ui_doc.get("activeBatchId") or "").strip().strip('"')
                raw_cleared = str(ui_doc.get("batchQueueCleared") or "").strip().strip('"').lower()
                queue_was_cleared = raw_cleared in {"1", "true", "yes"}
            except Exception:
                saved_bid = ""
        found = _find_batch_manifest(saved_bid) if saved_bid else None
        # HR-69-CLEAR-QUEUE-PERSIST: Never resurrect a batch manifest that was explicitly cleared from the queue view.
        if found is not None and (bool(found[1].get("cleared_from_queue_view")) or queue_was_cleared):
            found = None
        if found is None and not queue_was_cleared:
            proj = store.ensure_default_project()
            bdir = _batches_dir(str(proj["id"]))
            manifests = sorted(
                (p for p in bdir.glob("batch-*.json") if p.is_file() and not is_link_or_reparse_point(p)),
                key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                reverse=True,
            )
            for mf_p in manifests:
                try:
                    cand_doc = json.loads(mf_p.read_text(encoding="utf-8"))
                except Exception:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/detection_actions.py:2174", exc_info=True)
                    continue
                if not isinstance(cand_doc, dict) or not cand_doc.get("batch_id"):
                    continue
                if bool(cand_doc.get("cleared_from_queue_view")):
                    continue
                found = (str(proj["id"]), cand_doc)
                break
        if found is None:
            return {"active": False, "cleared": queue_was_cleared, "batch": None}
        hydrated = _hydrate_batch_status(found[1], nudge_pump=True)
        return {"active": bool(hydrated.get("active")), "cleared": False, "batch": hydrated}

    @router.post("/api/v1/detect/batch-folder-job/clear-queue")
    def clear_server_batch_folder_queue(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Cancel pending queued batch/inference jobs and optionally clear the persistent batch queue view."""
        # HR-62-BATCH-QUEUE-CLEAR: Drain pending queued jobs and mark batch manifests cleared across refreshes.
        from ..job_lifecycle import JobLifecycleError, JobLifecycleService

        body = payload if isinstance(payload, dict) else {}
        req_bid = str(body.get("batch_id") or "").strip()
        cancel_running = bool(body.get("cancel_running", False))
        clear_view = bool(body.get("clear_view", True))

        proj = store.ensure_default_project()
        proj_id = str(proj["id"])
        svc = JobLifecycleService(store=store, app_home=app_home)

        drained = (
            store.clear_queued_inference_jobs(proj_id)
            if hasattr(store, "clear_queued_inference_jobs")
            else {"cancelled_job_ids": [], "cancelled_count": 0}
        )
        cancelled_set: set[str] = set(drained.get("cancelled_job_ids") or [])

        bdir = _batches_dir(proj_id)
        manifests_to_touch: list[tuple[str, dict[str, Any]]] = []
        if req_bid:
            found_req = _find_batch_manifest(req_bid)
            if found_req is not None:
                manifests_to_touch.append(found_req)
        for mf_p in sorted(bdir.glob("batch-*.json")):
            if not mf_p.is_file() or is_link_or_reparse_point(mf_p):
                continue
            try:
                doc = json.loads(mf_p.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and doc.get("batch_id"):
                    if not any(m[1].get("batch_id") == doc.get("batch_id") for m in manifests_to_touch):
                        manifests_to_touch.append((proj_id, doc))
            except Exception:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/detection_actions.py:2223", exc_info=True)
                continue

        for m_pid, manifest in manifests_to_touch:
            changed = False
            for s in (manifest.get("sites") or []):
                jid = str(s.get("job_id") or "").strip()
                if not jid:
                    continue
                jdoc = store.get_job_status(jid) or {}
                jst = str(jdoc.get("status") or "").lower()
                if jst == "queued" or (cancel_running and jst == "running"):
                    try:
                        svc.cancel(jid)
                        cancelled_set.add(jid)
                        changed = True
                    except JobLifecycleError:
                        logging.getLogger(__name__).debug("Job %s already terminal during batch cancel", jid)
            if clear_view and not manifest.get("cleared_from_queue_view"):
                manifest["cleared_from_queue_view"] = True
                changed = True
            if changed:
                manifest["stop_requested"] = "cleared"
                _write_batch_manifest(m_pid, manifest)

        if cancel_running and hasattr(store, "get_accelerator_queue"):
            try:
                q_now = store.get_accelerator_queue(limit=100)
                for entry in (q_now.get("entries") or []):
                    if isinstance(entry, dict) and entry.get("kind") == "inference":
                        ejid = str(entry.get("job_id") or "")
                        est = str(entry.get("status") or "").lower()
                        if ejid and (est == "queued" or (cancel_running and est == "running")):
                            try:
                                svc.cancel(ejid)
                                cancelled_set.add(ejid)
                            except JobLifecycleError:
                                logging.getLogger(__name__).debug("Queued job %s already finished during queue clear", ejid)
            except Exception:
                logging.getLogger(__name__).debug("Secondary queue cancellation sweep skipped", exc_info=True)

        if ui_state is not None and clear_view:
            try:
                # All UIStateStore values MUST be strings (`ui_state.py:90`).
                ui_state.update({
                    "activeBatchId": "",
                    "batchQueueCleared": "true",
                    "det.activeBatchId": '""',
                    "det.batchSites": "[]",
                    "det.batchStatus": '""',
                    "det.batchSkipped": "[]",
                })
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback clearing ui_state batch queue", exc_info=True)

        q_after = store.get_accelerator_queue(limit=100) if hasattr(store, "get_accelerator_queue") else {"entries": [], "queued_count": 0, "running_count": 0}
        return {
            "ok": True,
            "cancelled_job_ids": sorted(cancelled_set),
            "cancelled_count": len(cancelled_set),
            "cleared_view": clear_view,
            "queue": q_after,
        }

    @router.get("/api/v1/detect/batch-folder-job/{batch_id}/status")
    def get_server_batch_folder_job_status(batch_id: str) -> dict[str, Any]:
        found = _find_batch_manifest(batch_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Batch folder job not found.")
        return _hydrate_batch_status(found[1], nudge_pump=True)

    @router.post("/api/v1/detect/batch-folder-job/{batch_id}/cancel")
    def cancel_server_batch_folder_job(batch_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Cancel remaining queued batch sites ('after_current') or also cancel the active running site ('immediate')."""
        from ..job_lifecycle import JobLifecycleError, JobLifecycleService

        found = _find_batch_manifest(batch_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Batch folder job not found.")
        proj_id, manifest = found
        mode = str((payload or {}).get("mode") or "after_current").strip().lower()
        if mode not in {"after_current", "immediate"}:
            mode = "after_current"
        svc = JobLifecycleService(store=store, app_home=app_home)
        cancelled_jids: list[str] = []
        for s in (manifest.get("sites") or []):
            jid = str(s.get("job_id") or "")
            if not jid:
                continue
            jdoc = store.get_job_status(jid) or {}
            jst = str(jdoc.get("status") or "").lower()
            if jst == "queued" or (mode == "immediate" and jst == "running"):
                try:
                    svc.cancel(jid)
                    cancelled_jids.append(jid)
                except JobLifecycleError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1771")
        manifest["stop_requested"] = mode
        _write_batch_manifest(proj_id, manifest)
        return {
            **_hydrate_batch_status(manifest, nudge_pump=False),
            "cancelled_job_ids": cancelled_jids,
        }

    @router.post("/api/v1/detect/score-exported-geojson")
    def score_exported_geojson_files(payload: dict[str, Any]) -> dict[str, Any]:
        """Compare actual exported polygons with separately hand-marked reference vectors."""
        from ..detection_metrics import score_exported_geojson
        paths = []
        for key in ("reference_path", "prediction_path"):
            value = str(payload.get(key) or "").strip()
            if not value:
                raise HTTPException(status_code=422, detail=f"{key} is required.")
            if hosted_data_root is not None:
                try:
                    value = _constrain_hosted_input_path(value, hosted_data_root=hosted_data_root, upload_root=upload_root,
                                                         app_home=app_home, label=key)
                except (ValueError, OSError, PathBoundaryError) as exc:
                    raise HTTPException(status_code=403, detail=str(exc)) from exc
            paths.append(value)
        try:
            return score_exported_geojson(*paths, reference_crs=payload.get("reference_crs"), prediction_crs=payload.get("prediction_crs"))
        except (ValueError, OSError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/detect/{job_id}/reconcile-previous-scan")
    def reconcile_detect_job_with_previous_scan(job_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Reconcile a completed multi-scan inference job against an earlier scan of the same site."""
        from ..filesystem import PathBoundaryError, reject_linked_path_components, resolve_within_root
        from ..multiscan_reconciliation import reconcile_job_with_previous_scan

        body = payload if isinstance(payload, dict) else {}
        prev_gj = str(body.get("previous_scan_geojson_path") or "").strip() or None
        if prev_gj and hosted_data_root is not None:
            try:
                cand = Path(prev_gj).expanduser()
                reject_linked_path_components(hosted_data_root, cand, label="previous_scan_geojson_path")
                prev_gj = str(resolve_within_root(hosted_data_root, cand, label="previous_scan_geojson_path", must_exist=True))
            except (PathBoundaryError, OSError, ValueError) as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        try:
            return reconcile_job_with_previous_scan(
                store,
                job_id,
                mode_policy=str(body.get("mode") or body.get("previous_scan_reconciliation_mode") or "conservative_retain"),
                previous_job_id=(str(body.get("previous_scan_job_id") or "").strip() or None),
                previous_geojson_path=prev_gj,
                persist=bool(body.get("persist", True)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/detect/batch-feedback")
    def get_detect_batch_feedback(project_id: str | None = None) -> dict[str, Any]:
        """Return persistent Batch Process accuracy feedback, weak-class repeat boosts, and confidence calibration."""
        from ..batch_feedback import get_batch_feedback_snapshot
        pid = str(project_id or "").strip() or str((store.ensure_default_project() or {}).get("id") or "default")
        return get_batch_feedback_snapshot(app_home, pid)

    @router.post("/api/v1/detect/batch-feedback/reset")
    def reset_detect_batch_feedback(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Reset persisted Batch Process accuracy feedback and confidence calibration for a new model cycle."""
        from ..batch_feedback import reset_batch_feedback
        body = payload if isinstance(payload, dict) else {}
        pid = str(body.get("project_id") or "").strip() or str((store.ensure_default_project() or {}).get("id") or "default")
        return reset_batch_feedback(app_home, pid)

    @router.post("/api/v1/detect/{job_id}/discover-missing-modules")
    def discover_job_missing_modules(job_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """AUD-16: Discover candidate missing-module layout gaps gated on a supplied module footprint layer."""
        from ..module_association import ModuleAssociationError, discover_missing_module_gaps, load_module_catalog

        body = payload if isinstance(payload, dict) else {}
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=409, detail="Missing-module discovery requires a completed inference job.")
        res_doc = job["result"]
        req_doc = job.get("request") if isinstance(job.get("request"), dict) else {}
        fp_path = str(body.get("module_footprints_path") or req_doc.get("module_footprints_path") or "").strip()
        if not fp_path:
            raise HTTPException(status_code=422, detail="module_footprints_path is required to gate layout-gap missing-module discovery.")
        if hosted_data_root is not None:
            try:
                fp_path = _constrain_hosted_input_path(
                    fp_path, hosted_data_root=hosted_data_root, upload_root=upload_root,
                    app_home=app_home, label="module_footprints_path",
                ) or fp_path
            except (ValueError, OSError, PathBoundaryError) as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc

        ortho_asset = next(
            (a for a in (res_doc.get("assets") or []) if isinstance(a, dict) and a.get("coordinate_space") == "georeferenced" and a.get("asset_path")),
            None,
        )
        if ortho_asset is None:
            raise HTTPException(status_code=422, detail="No georeferenced orthomosaic asset found on this job.")
        ortho_crs = str(ortho_asset.get("crs_wkt") or ortho_asset.get("crs") or "").strip()
        if not ortho_crs:
            raise HTTPException(status_code=422, detail="Orthomosaic asset lacks CRS metadata.")

        run_id = str(job.get("run_id") or "")
        existing_dets = store.list_detections(run_id, include_retired=False, include_excluded=False) if run_id else []
        try:
            catalog = load_module_catalog(fp_path, ortho_crs)
            discovery = discover_missing_module_gaps(
                str(ortho_asset["asset_path"]),
                catalog,
                existing_detections=existing_dets,
                zscore_threshold=float(body.get("zscore_threshold") or 2.2),
                max_candidates=min(2000, max(1, int(body.get("max_candidates") or 500))),
            )
        except (ModuleAssociationError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        persisted_count = 0
        if bool(body.get("persist", False)) and run_id and discovery.get("candidates"):
            existing_ids = {str(d.get("id") or "") for d in existing_dets}
            new_rows = [c for c in discovery["candidates"] if str(c.get("id") or "") not in existing_ids]
            if new_rows:
                updated_res = json.loads(json.dumps(res_doc))
                target_asset = next(
                    (
                        a for a in (updated_res.get("assets") or [])
                        if isinstance(a, dict)
                        and a.get("coordinate_space") == "georeferenced"
                        and str(a.get("asset_path") or "") == str(ortho_asset["asset_path"])
                    ),
                    None,
                )
                if target_asset is not None:
                    cur_dets = list(target_asset.get("detections") or [])
                    cur_ids = {str(d.get("id") or "") for d in cur_dets if isinstance(d, dict)}
                    to_append = [c for c in new_rows if str(c.get("id") or "") not in cur_ids]
                    if to_append:
                        cur_dets.extend(to_append)
                        target_asset["detections"] = cur_dets
                        target_asset["detection_count"] = len(cur_dets)
                        updated_res["detection_count"] = sum(
                            len(a.get("detections") or [])
                            for a in (updated_res.get("assets") or [])
                            if isinstance(a, dict) and not a.get("detail_only")
                        )
                        store.persist_inference_result(job_id, updated_res)
                        store.update_job(job_id, result=updated_res)
                        persisted_count = len(to_append)
        return {**discovery, "job_id": job_id, "persisted_count": persisted_count}

    @router.post("/api/v1/detect/{job_id}/resume", status_code=202)
    def resume_interrupted_detect_job(job_id: str) -> dict[str, Any]:
        """AUD-21: Idempotently re-queue an interrupted, cancelled, or failed inference job."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        cur_status = str(job.get("status") or "").lower()
        if cur_status in {"queued", "running"}:
            return {"ok": True, "already_active": True, "job_id": job_id, "resumed_job_id": job_id, "status": cur_status}
        if cur_status == "completed":
            raise HTTPException(status_code=409, detail="Inference job already completed; resume is only for interrupted/failed/cancelled jobs.")
        req_doc = job.get("request") if isinstance(job.get("request"), dict) else {}
        if not req_doc:
            raise HTTPException(status_code=422, detail="Original inference request payload is unavailable for resume.")

        project_id = str(job.get("project_id") or (store.ensure_default_project() or {}).get("id") or "default")
        # Idempotency check: if an active resumed child job already exists, return it instead of duplicating work.
        try:
            recent = store.list_jobs(project_id, limit=100) if hasattr(store, "list_jobs") else []
            for rj in recent:
                if str(rj.get("kind") or "") == "inference" and str(rj.get("status") or "").lower() in {"queued", "running"}:
                    rj_req = rj.get("request") if isinstance(rj.get("request"), dict) else {}
                    if str(rj_req.get("resumed_from_job_id") or "") == job_id:
                        return {
                            "ok": True,
                            "already_active": True,
                            "job_id": job_id,
                            "resumed_job_id": str(rj.get("job_id") or rj.get("id") or ""),
                            "status": str(rj.get("status") or "queued"),
                        }
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal active-resume scan skip", exc_info=True)

        run_cfg = {**req_doc, "resumed_from_job_id": job_id}
        model_id = str(req_doc.get("model_id") or "") or None
        if not model_id and job.get("run_id"):
            try:
                rdoc = store.get_run(str(job["run_id"])) if hasattr(store, "get_run") else None
                if isinstance(rdoc, dict) and rdoc.get("model_version_id"):
                    model_id = str(rdoc["model_version_id"])
            except Exception:
                model_id = None
        new_jid = uuid.uuid4().hex
        enq_jid, enq_rid, dup = store.enqueue_hosted_inference_job(
            new_jid, project_id, str(req_doc.get("mode") or "ortho_only"), model_id, run_cfg
        )
        if inference_dispatch_mode != "external" and callable(pump_inference_queue):
            try:
                pump_inference_queue()
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal pump skip during detect job resume", exc_info=True)
        return {
            "ok": True,
            "already_active": bool(dup),
            "job_id": job_id,
            "resumed_job_id": enq_jid,
            "run_id": enq_rid,
            "status": "queued",
        }

    @router.post("/api/v1/detect/batch-folder-job/{batch_id}/resume", status_code=202)
    def resume_interrupted_batch_folder_job(batch_id: str) -> dict[str, Any]:
        """AUD-21: Idempotently re-queue only interrupted, failed, or cancelled sites in a Batch Folder manifest."""
        found = _find_batch_manifest(batch_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Batch folder job not found.")
        proj_id, manifest = found
        sites_in = list(manifest.get("sites") or [])
        resumed_sites: list[dict[str, Any]] = []
        skipped_completed = 0
        already_active = 0

        for s in sites_in:
            jid = str(s.get("job_id") or "")
            jdoc = store.get_job(jid) if jid else None
            jst = str((jdoc or {}).get("status") or s.get("status") or "").lower()
            if s.get("skipped_already_done") or jst == "completed":
                skipped_completed += 1
                continue
            if jst in {"queued", "running"}:
                already_active += 1
                continue
            req_doc = (jdoc or {}).get("request") if isinstance((jdoc or {}).get("request"), dict) else None
            if not req_doc:
                continue
            run_cfg = {**req_doc, "resumed_from_job_id": jid, "batch_id": batch_id}
            model_id = str(req_doc.get("model_id") or "") or None
            if not model_id and (jdoc or {}).get("run_id") and hasattr(store, "get_run"):
                try:
                    rdoc = store.get_run(str(jdoc["run_id"]))
                    if isinstance(rdoc, dict) and rdoc.get("model_version_id"):
                        model_id = str(rdoc["model_version_id"])
                except Exception:
                    model_id = None
            new_jid = uuid.uuid4().hex
            enq_jid, enq_rid, _dup = store.enqueue_hosted_inference_job(
                new_jid, proj_id, "ortho_only", model_id, run_cfg
            )
            s["previous_job_id"] = jid
            s["job_id"] = enq_jid
            s["run_id"] = enq_rid
            s["status"] = "queued"
            resumed_sites.append({"site_label": s.get("site_label"), "previous_job_id": jid, "job_id": enq_jid})

        manifest["stop_requested"] = None
        manifest["resumed_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _write_batch_manifest(proj_id, manifest)
        if resumed_sites and inference_dispatch_mode != "external" and callable(pump_inference_queue):
            try:
                pump_inference_queue()
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal pump skip during batch resume", exc_info=True)
        return {
            **_hydrate_batch_status(manifest, nudge_pump=False),
            "ok": True,
            "resumed_count": len(resumed_sites),
            "resumed_sites": resumed_sites,
            "skipped_completed_count": skipped_completed,
            "already_active_count": already_active,
        }

    return router
