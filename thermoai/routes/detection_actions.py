"""Detection review, editing, lineage and missed-issue endpoints."""
import json
from pathlib import Path
from typing import Any, Callable

try:
    from fastapi import APIRouter, HTTPException
except ImportError:  # pragma: no cover - headless worker/test fallback
    APIRouter = Any  # type: ignore[misc,assignment]
    class HTTPException(Exception):  # type: ignore[no-redef]
        def __init__(self, status_code: int, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

from ..filesystem import PathBoundaryError, is_link_or_reparse_point, reject_linked_path_components, resolve_within_root
from ..store import SQLiteStore, StoreError
from ..schemas import ReviewDecisionRequest, DetectionEditRequest, ReviewedMissedIssueRequest, DetectionSaveAllRequest, ImportMissedGeoJSONRequest, CheckIssueInRawImagesRequest, BatchDetectDiscoverRequest, ClearAllDetectionsRequest, OpenManualWorkspaceRequest, AttachReflectanceMapRequest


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
            continue
    raise ValueError(f"{label} is outside permitted hosted directories (SOLARPV_DATA_ROOT).")


def save_reviewed_missed_issue(store: SQLiteStore, app_home: Path, job_id: str, request: ReviewedMissedIssueRequest) -> dict[str, Any]:
    """Save an existing manually drawn OBB as a separate training-only sample."""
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

        from ..module_types import consolidate_class_index_for_technology
        j_req_cfg = (job.get("request") or {}) if isinstance(job, dict) else {}
        run_mod_type = str(j_req_cfg.get("module_type") or result.get("module_type") or "")
        run_consolidate = bool(j_req_cfg.get("consolidate_technology_classes", True))
        train_cls_idx = consolidate_class_index_for_technology(int(request.class_index), run_mod_type, consolidate=run_consolidate)
        train_cls_item = next((item for item in entries if int(item["model_index"]) == train_cls_idx), class_item)
        is_1x_hotspot = bool(str(train_cls_item["name"]) == "hotspot" and j_req_cfg.get("exclude_hotspots_from_2x_weight", False))
        is_matched_tp = request.annotation_id.startswith("man-det-") or is_1x_hotspot
        output_root = app_home / ("reviewed_confirmed_positives" if is_matched_tp else "reviewed_missed_issues") / context["project_id"]
        saved = export_reviewed_missed_issue(
            asset_path=source, polygon=request.polygon,
            class_id=int(train_cls_item["class_id"]), class_index=train_cls_idx,
            output_root=output_root, annotation_id=request.annotation_id,
            project_id=context["project_id"], job_id=job_id, taxonomy=canonical_class_taxonomy(),
            oversample_missed=not is_matched_tp,
        )
        taxonomy = canonical_class_taxonomy()
        dataset_id = store.register_dataset(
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
                pass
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
                                    pass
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
                pass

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
            pass

        record = store.record_reviewed_missed_issue(
            job_id=job_id, asset_id=context["asset_id"], dataset_id=dataset_id,
            annotation_id=request.annotation_id, model_index=request.class_index,
            class_id=int(class_item["class_id"]), class_name=str(class_item["name"]),
            class_display_name=str(class_item["display_name"]), polygon=request.polygon,
            coordinate_space=str(source_asset.get("coordinate_space")), width=width, height=height,
            sample_image_path=saved["image_path"], sample_label_path=saved["label_path"],
            notes=request.notes,
            review_status=getattr(request, "review_status", "confirmed") or "confirmed",
            extra_measurement=extra_meas,
        )
        return {**saved, **record, **extra_meas, "dataset_path": str(output_root),
                "dataset_yaml": saved["dataset_yaml"], "sample_count": saved["sample_count"],
                "active_class_indices": [request.class_index],
                "training_only": True, "taxonomy_profile": taxonomy["name"]}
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
                        pass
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
        pass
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
                         upload_root: Path | None = None) -> APIRouter:
    """Reuse the authoritative store and module-association updater."""
    router = APIRouter()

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
            pass

    @router.post("/api/v1/detections/{detection_id}/review")
    def review_detection(detection_id: str, request: ReviewDecisionRequest) -> dict[str, Any]:
        try:
            from ..negative_samples import remove_reviewer_hard_negative_crop, sync_reviewer_hard_negative_crop
            res = store.review_detection(detection_id, request.model_dump())
            st_norm = str(request.status or "").strip()
            if st_norm == "rejected":
                _purge_tp_feedback_for_detection_id(detection_id)
                sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id="", detection_id=detection_id)
            elif st_norm in {"confirmed", "needs_review"}:
                remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id="", detection_id=detection_id)
            return res
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/v1/detections/{detection_id}/exclude")
    def exclude_detection(detection_id: str) -> dict[str, Any]:
        """Exclude a false detection from normal review exports and harvest as a 2.0x reviewer-verified hard negative."""
        try:
            from ..negative_samples import sync_reviewer_hard_negative_crop
            res = store.set_detection_excluded(detection_id, True)
            _purge_tp_feedback_for_detection_id(detection_id)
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
        return edit_detection_action(store, job_id, detection_id, safe_req, refresh_detection_module_association)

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
                        entries.append(rec)
                        if len(entries) >= safe_limit:
                            break
            except Exception:
                pass
        return {
            "job_id": job_id,
            "log_file_path": str(txt_path),
            "jsonl_file_path": str(jsonl_path),
            "count": len(entries),
            "entries": entries,
        }

    @router.post("/api/v1/detect/{job_id}/clear-all")
    def clear_all_job_detections(job_id: str, request: ClearAllDetectionsRequest | None = None) -> dict[str, Any]:
        """Retire all active detections on the run (or one asset) so a manually reviewed GeoJSON can be imported cleanly."""
        from ..annotation import delete_reviewed_missed_issue, remove_confirmed_positive_feedback_for_detection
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
            project_id = str(job.get("project_id") or "")
            if project_id:
                review_output_root = app_home / "reviewed_missed_issues" / project_id
                tp_clear_root = app_home / "reviewed_confirmed_positives" / project_id
                for cid in cleared.get("cleared_ids") or []:
                    try:
                        if str(cid).startswith("man-"):
                            delete_reviewed_missed_issue(output_root=review_output_root, annotation_id=str(cid))
                            delete_reviewed_missed_issue(output_root=tp_clear_root, annotation_id=str(cid))
                        else:
                            remove_confirmed_positive_feedback_for_detection(
                                tp_clear_root, job_id=job_id, detection_id=str(cid), asset_path=safe_asset
                            )
                    except Exception:
                        pass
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
            return discover_batch_detect_pairs(
                safe_root,
                default_module_type=request.module_type,
                master_geojson_path=safe_master,
            )
        except BatchDetectCompareError as exc:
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
            run_id = store.create_inference_run_job_if_idle(
                job_id, project_id, "ortho_only", None,
                {
                    "mode": "orthomosaic_only",
                    "asset_path": str(resolved_asset),
                    "reflectance_map_path": resolved_refl_str,
                    "module_type": mod_type,
                    "manual_workspace": True,
                },
            )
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
        from ..annotation import delete_reviewed_missed_issue, remove_confirmed_positive_feedback_for_detection

        job = store.get_job_summary(job_id)
        if job is None or job.get("kind") != "inference" or job.get("status") != "completed":
            raise HTTPException(status_code=422, detail="Save All requires a completed inference job.")
        project_id = str(job.get("project_id") or "")
        review_output_root = app_home / "reviewed_missed_issues" / project_id
        tp_output_root = app_home / "reviewed_confirmed_positives" / project_id

        latest_by_id: dict[str, Any] = {}
        for item in request.items:
            if item.id in latest_by_id:
                del latest_by_id[item.id]
            latest_by_id[item.id] = item

        manual_synced = 0
        manual_removed = 0
        geometry_or_class_saved = 0
        review_saved = 0
        exclusions_saved = 0
        deleted_saved = 0
        results: list[dict[str, Any]] = []

        for det_id, item in latest_by_id.items():
            if not item.deleted and hosted_data_root is not None:
                try:
                    safe_item_asset = _constrain_hosted_input_path(
                        item.asset_path, hosted_data_root=hosted_data_root,
                        upload_root=upload_root, app_home=app_home, label="Review asset path",
                    )
                    if safe_item_asset and safe_item_asset != item.asset_path:
                        item = item.model_copy(update={"asset_path": safe_item_asset})
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
            is_manual = bool(item.manual or str(det_id).startswith("man-"))
            if item.deleted:
                if is_manual and project_id:
                    r_m = delete_reviewed_missed_issue(output_root=review_output_root, annotation_id=det_id)
                    r_tp = delete_reviewed_missed_issue(output_root=tp_output_root, annotation_id=det_id)
                    if r_m or r_tp:
                        manual_removed += 1
                elif project_id:
                    remove_confirmed_positive_feedback_for_detection(
                        tp_output_root, job_id=job_id, detection_id=det_id, asset_path=item.asset_path
                    )
                try:
                    store.retire_detection(job_id, det_id)
                except StoreError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                deleted_saved += 1
                results.append({"id": det_id, "action": "deleted", "manual": is_manual})
                continue

            if is_manual:
                eff_status = str(item.review_status or "confirmed")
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
                            store.review_detection(det_id, {"status": eff_status, "notes": str(item.notes or "")[:1000]})
                            review_saved += 1
                        if str(det_id).startswith("man-det-"):
                            from ..negative_samples import sync_reviewer_hard_negative_crop
                            sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=det_id)
                    except StoreError:
                        pass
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
                        notes=str(item.notes or "")[:1000],
                        review_status=eff_status,
                    ),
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

            item_res: dict[str, Any] = {"id": det_id, "manual": False}
            if item.edit_geometry_or_class and item.class_index is not None and item.polygon and len(item.polygon) == 4:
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

            if item.excluded is not None:
                try:
                    excl_res = store.set_detection_excluded(det_id, bool(item.excluded))
                    exclusions_saved += 1
                    item_res["excluded"] = bool(excl_res.get("excluded"))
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

            if item.edit_review and item.review_status:
                try:
                    rev_res = store.review_detection(
                        det_id,
                        {"status": item.review_status, "notes": str(item.notes if item.notes is not None else "")},
                    )
                    review_saved += 1
                    item_res["review_status"] = rev_res.get("status")
                    item_res["notes"] = rev_res.get("notes")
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

            results.append(item_res)

        return {
            "status": "saved",
            "job_id": job_id,
            "processed_count": len(latest_by_id),
            "manual_synced_to_reviewed_missed_issues": manual_synced,
            "manual_removed_from_reviewed_missed_issues": manual_removed,
            "geometry_or_class_saved": geometry_or_class_saved,
            "review_decisions_saved": review_saved,
            "exclusions_saved": exclusions_saved,
            "deleted_saved": deleted_saved,
            "results": results,
        }

    return router
