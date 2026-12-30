"""Reviewed image-detection ZIP refresh/download and GeoJSON export routes."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

import hashlib
import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from ..filesystem import PathBoundaryError, resolve_within_root
from ..schemas import GeoJSONExportRequest
from ..store import SQLiteStore, StoreError


def build_router(*, store: SQLiteStore, app_home: Path, state: Any) -> APIRouter:
    """Register detection export and reviewed-ZIP refresh routes."""
    router = APIRouter(tags=["detection-exports"])

    def _persist_review_zip_task(
        job_id: str,
        task_id: str,
        status: str,
        *,
        descriptor: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        """Persist reviewed-ZIP lifecycle without changing the inference job's terminal status."""
        current = store.get_raw_job_result(job_id)
        if current is None or current.get("kind") != "inference":
            raise StoreError("Inference job disappeared while refreshing its reviewed image ZIP.")
        result = dict(current.get("result") or {})
        task: dict[str, Any] = {"task_id": task_id, "status": status, "updated_at": datetime.now(timezone.utc).isoformat()}
        if descriptor is not None:
            result["image_detection_zip"] = descriptor
            task["descriptor"] = descriptor
        if error:
            task["error"] = str(error)
        result["review_image_zip_task"] = task
        progress = dict(current.get("progress") or {})
        progress["review_image_zip"] = task
        store.update_job(
            job_id,
            result=result,
            progress=progress,
            message=("Reviewed image ZIP refreshed." if status == "completed" else f"Reviewed image ZIP {status}."),
        )
        return task

    def _build_reviewed_image_detection_zip(job_id: str, task_id: str) -> dict[str, Any]:
        """Build an updated annotated-image ZIP away from the HTTP request thread."""
        from ..config import load_class_map
        from ..export import create_image_detection_zip

        job = store.get_raw_job_result(job_id)
        if job is None or job.get("kind") != "inference":
            raise StoreError("Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise StoreError("The reviewed image ZIP is available after inference completes.")
        result = dict(job["result"])
        image_assets = result.get("image_detection_assets")
        source_root_value = result.get("image_zip_source_root")
        metadata = dict(result.get("image_zip_metadata") or {})
        if not isinstance(image_assets, list) or not image_assets:
            evidence_ref = result.get("image_detection_evidence_ref")
            if evidence_ref:
                try:
                    from ..inference_evidence import read_image_detection_evidence
                    image_assets = read_image_detection_evidence(
                        app_home, str(job.get("project_id") or ""), job_id, str(evidence_ref)
                    )
                except Exception as evidence_exc:
                    raise StoreError(f"Persisted source-image evidence is unavailable: {evidence_exc}") from evidence_exc
        if not isinstance(image_assets, list) or not image_assets or not source_root_value:
            # Orthomosaic-Only / Batch run: rebuild reviewed orthomosaic detection ZIP directly from persisted detections!
            from ..export import create_orthomosaic_detection_zip
            ortho_assets = [a for a in (result.get("assets") or []) if isinstance(a, dict) and not a.get("detail_only")] or list(result.get("assets") or [])
            if not ortho_assets:
                raise StoreError("This inference run has no persisted assets for ZIP regeneration.")
            live_rows = store.list_detections(str(job.get("run_id") or ""), include_retired=False, include_excluded=True)
            active_rows = [r for r in live_rows if not r.get("excluded")]
            excl_cnt = len(live_rows) - len(active_rows)
            project_id = str(job["project_id"])
            export_dir = app_home / "projects" / project_id / "exports"
            export_dir.mkdir(parents=True, exist_ok=True)
            previous = dict(result.get("image_detection_zip") or {})
            prev_stem = Path(str(previous.get("storage_name") or f"{job_id[:12]}_ortho_detections.zip")).stem
            storage_name = f"{prev_stem}_reviewed_{uuid.uuid4().hex[:8]}.zip"
            archive_path = export_dir / storage_name
            def _norm_ap(v: Any) -> str:
                s = str(v or "").strip()
                return os.path.normcase(os.path.normpath(s)) if s else ""

            enriched_ortho_assets = [
                {
                    **a,
                    "detections": [
                        r for r in active_rows
                        if not a.get("asset_path") or not r.get("asset_path") or _norm_ap(r.get("asset_path")) == _norm_ap(a.get("asset_path"))
                    ],
                }
                for a in ortho_assets
            ]
            arc_res = create_orthomosaic_detection_zip(
                enriched_ortho_assets,
                output_path=archive_path,
                archive_root_name=str(metadata.get("archive_root_name") or prev_stem),
                metadata={**metadata, "reviewed_export": True, "excluded_detection_count": excl_cnt, "reviewed_from_job": job_id},
                class_map=load_class_map(),
                include_overview=False,
            )
            export_id = store.register_export(
                project_id, "image_detection_zip", archive_path, run_id=job.get("run_id"), job_id=job_id,
                sha256=arc_res["sha256"],
                metadata={"file_name": arc_res["file_name"], "detection_count": arc_res["detection_count"], "reviewed": True},
            )
            descriptor = {
                "export_id": export_id, "file_name": arc_res["file_name"], "storage_name": storage_name,
                "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                "image_count": arc_res["image_count"], "annotated_image_count": arc_res["annotated_image_count"],
                "metadata_inventory_count": arc_res["metadata_inventory_count"], "detection_count": arc_res["detection_count"],
                "omitted_image_count": 0, "sha256": arc_res["sha256"], "file_size_bytes": arc_res["file_size_bytes"],
                "reviewed": True, "excluded_detection_count": excl_cnt,
            }
            latest = store.get_raw_job_result(job_id) or job
            latest_result = dict(latest.get("result") or {})
            latest_result["image_detection_zip"] = descriptor
            completed_task = {"task_id": task_id, "status": "completed", "descriptor": descriptor, "updated_at": datetime.now(timezone.utc).isoformat()}
            latest_result["review_image_zip_task"] = completed_task
            latest_progress = dict(latest.get("progress") or {})
            latest_progress["review_image_zip"] = completed_task
            store.update_job(job_id, result=latest_result, progress=latest_progress, message="Inference completed; reviewed orthomosaic ZIP refreshed.")
            return descriptor
        detections = {
            item["id"]: item
            for item in store.list_detections(str(job.get("run_id") or ""), include_retired=False, include_excluded=True)
        }
        class_map = load_class_map()
        regenerated_assets = []
        excluded_count = 0
        for asset in image_assets:
            if not isinstance(asset, dict):
                continue
            cloned = dict(asset)
            rows = []
            for detection in asset.get("detections") or []:
                if not isinstance(detection, dict):
                    continue
                canonical_id = str(detection.get("canonical_review_detection_id") or detection.get("id") or "")
                persisted = detections.get(canonical_id)
                if persisted and persisted.get("excluded"):
                    excluded_count += 1
                    continue
                item = dict(detection)
                if persisted:
                    index = int(persisted["model_index"])
                    class_info = class_map.model_by_index.get(index)
                    item.update({
                        "class_index": index,
                        "class_id": int(persisted["class_id"]),
                        "review_status": persisted["review_status"],
                        "notes": persisted.get("notes") or "",
                        "excluded": False,
                        "module_id": persisted.get("module_id"),
                        "module_association": persisted.get("module_association"),
                    })
                    if class_info:
                        from ..config import inference_display_name
                        item["class_name"] = class_info["name"]
                        item["class_display_name"] = inference_display_name(class_info)
                    p_geom = dict_or_empty(persisted.get("geometry"))
                    p_poly = p_geom.get("polygon") or persisted.get("polygon")
                    try:
                        same_img = (
                            bool(persisted.get("asset_path")) and bool(asset.get("asset_path"))
                            and Path(str(persisted["asset_path"])).expanduser().resolve()
                            == Path(str(asset["asset_path"])).expanduser().resolve()
                        )
                    except (OSError, RuntimeError):
                        same_img = False
                    if same_img and isinstance(p_poly, list) and len(p_poly) >= 3:
                        item["polygon"] = p_poly
                        item["edited"] = True
                rows.append(item)
            cloned["detections"] = rows
            if rows:
                regenerated_assets.append(cloned)
        if not regenerated_assets:
            raise StoreError("All source-image detections are excluded; there is nothing left to annotate in the ZIP.")

        project_id = str(job["project_id"])
        export_dir = app_home / "projects" / project_id / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        previous = dict(result.get("image_detection_zip") or {})
        previous_name = Path(str(previous.get("storage_name") or f"{job_id[:12]}_image_detections.zip")).stem
        storage_name = f"{previous_name}_reviewed_{uuid.uuid4().hex[:8]}.zip"
        archive_path = export_dir / storage_name
        archive_result = create_image_detection_zip(
            regenerated_assets,
            source_root=source_root_value,
            anomaly_output_folder=(result.get("anomaly_output_folder") or None),
            output_path=archive_path,
            archive_root_name=str(metadata.get("archive_root_name") or previous_name),
            metadata={
                **metadata,
                "reviewed_export": True,
                "excluded_detection_count": excluded_count,
                "reviewed_from_job": job_id,
            },
            class_map=class_map,
            allowed_anomaly_output_root=app_home / "projects" / project_id / "anomaly_images",
        )
        export_id = store.register_export(
            project_id,
            "image_detection_zip",
            archive_path,
            run_id=job.get("run_id"),
            job_id=job_id,
            sha256=archive_result["sha256"],
            metadata={
                "file_name": archive_result["file_name"],
                "image_count": archive_result["image_count"],
                "annotated_image_count": archive_result["annotated_image_count"],
                "detection_count": archive_result["detection_count"],
                "excluded_detection_count": excluded_count,
                "reviewed": True,
            },
        )
        descriptor = {
            "export_id": export_id,
            "file_name": archive_result["file_name"],
            "storage_name": storage_name,
            "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
            "image_count": archive_result["image_count"],
            "annotated_image_count": archive_result["annotated_image_count"],
            "metadata_inventory_count": archive_result["metadata_inventory_count"],
            "detection_count": archive_result["detection_count"],
            "omitted_image_count": archive_result["omitted_image_count"],
            "sha256": archive_result["sha256"],
            "file_size_bytes": archive_result["file_size_bytes"],
            "reviewed": True,
            "excluded_detection_count": excluded_count,
        }
        latest = store.get_raw_job_result(job_id)
        if latest is None:
            raise StoreError("Inference job disappeared before reviewed ZIP completion could be recorded.")
        latest_result = dict(latest.get("result") or {})
        latest_result["image_detection_zip"] = descriptor
        completed_task = {
            "task_id": task_id,
            "status": "completed",
            "descriptor": descriptor,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        latest_result["review_image_zip_task"] = completed_task
        latest_progress = dict(latest.get("progress") or {})
        latest_progress["review_image_zip"] = completed_task
        store.update_job(
            job_id,
            result=latest_result,
            progress=latest_progress,
            message="Inference completed; reviewed image ZIP refreshed.",
        )
        return descriptor

    def _run_reviewed_image_zip_task(job_id: str, task_id: str) -> None:
        try:
            _persist_review_zip_task(job_id, task_id, "running")
            _build_reviewed_image_detection_zip(job_id, task_id)
            logging.info("Reviewed image ZIP task %s completed for inference job %s", task_id, job_id)
        except Exception as exc:
            logging.exception("Reviewed image ZIP task %s failed for inference job %s", task_id, job_id)
            try:
                _persist_review_zip_task(job_id, task_id, "failed", error=f"{type(exc).__name__}: {exc}")
            except Exception:
                logging.exception("Could not persist reviewed image ZIP failure for job %s", job_id)
        finally:
            with state.review_zip_tasks_lock:
                state.review_zip_tasks.pop(job_id, None)

    @router.post("/api/v1/detect/{job_id}/refresh-image-zip", status_code=202)
    def refresh_reviewed_image_detection_zip(job_id: str) -> dict[str, Any]:
        """Queue an updated reviewed-image ZIP and return immediately."""
        job = store.get_raw_job_result(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=409, detail="The reviewed image ZIP is available after inference completes.")
        image_assets = job["result"].get("image_detection_assets")
        evidence_ref = job["result"].get("image_detection_evidence_ref")
        source_root_value = job["result"].get("image_zip_source_root")
        ortho_assets = job["result"].get("assets")
        has_raw_evidence = bool((isinstance(image_assets, list) and image_assets) or evidence_ref) and bool(source_root_value)
        has_ortho_assets = isinstance(ortho_assets, list) and len(ortho_assets) > 0
        if not has_raw_evidence and not has_ortho_assets:
            raise HTTPException(status_code=409, detail="This inference run has no persisted source-image or orthomosaic assets for ZIP regeneration.")
        with state.review_zip_tasks_lock:
            active = state.review_zip_tasks.get(job_id)
            if active:
                return {
                    "job_id": job_id,
                    "task_id": active["task_id"],
                    "status": active["status"],
                    "status_url": f"/api/v1/detect/{job_id}/refresh-image-zip/status",
                }
            task_id = uuid.uuid4().hex
            task = {"task_id": task_id, "status": "queued"}
            state.review_zip_tasks[job_id] = task
        try:
            _persist_review_zip_task(job_id, task_id, "queued")
            thread = threading.Thread(
                target=_run_reviewed_image_zip_task,
                args=(job_id, task_id),
                daemon=True,
                name=f"reviewed-image-zip-{job_id[:8]}",
            )
            thread.start()
            with state.review_zip_tasks_lock:
                if state.review_zip_tasks.get(job_id, {}).get("task_id") == task_id:
                    state.review_zip_tasks[job_id]["status"] = "running"
            return {
                "job_id": job_id,
                "task_id": task_id,
                "status": "queued",
                "status_url": f"/api/v1/detect/{job_id}/refresh-image-zip/status",
            }
        except Exception as exc:
            with state.review_zip_tasks_lock:
                state.review_zip_tasks.pop(job_id, None)
            try:
                _persist_review_zip_task(job_id, task_id, "failed", error=f"{type(exc).__name__}: {exc}")
            except Exception:
                logging.exception("Could not persist reviewed image ZIP queue failure for %s", job_id)
            raise HTTPException(status_code=500, detail=f"Could not queue reviewed image ZIP: {exc}") from exc

    @router.get("/api/v1/detect/{job_id}/refresh-image-zip/status")
    def get_reviewed_image_zip_status(job_id: str) -> dict[str, Any]:
        """Poll only the small reviewed-ZIP task record, never the inference detections."""
        persisted = store.get_job_status(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        task = (persisted.get("progress") or {}).get("review_image_zip") or {}
        if not task:
            raise HTTPException(status_code=404, detail="No reviewed image ZIP task exists for this job.")
        if task.get("status") in {"queued", "running"}:
            with state.review_zip_tasks_lock:
                active = state.review_zip_tasks.get(job_id)
            if not active or active.get("task_id") != task.get("task_id"):
                try:
                    _persist_review_zip_task(
                        job_id,
                        str(task.get("task_id") or "unknown"),
                        "failed",
                        error="Reviewed ZIP worker is no longer attached; request a new refresh.",
                    )
                except Exception:
                    logging.exception("Could not persist interrupted reviewed ZIP task for %s", job_id)
                return {
                    "job_id": job_id,
                    **task,
                    "status": "failed",
                    "error": "Reviewed ZIP worker is no longer attached; request a new refresh.",
                }
        return {"job_id": job_id, **task}

    @router.get("/api/v1/detect/{job_id}/export-image-zip")
    def download_image_detection_zip(job_id: str):
        """Download the immutable per-image detection package created by this inference job."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed":
            raise HTTPException(status_code=409, detail="Image-detection ZIP is available after inference has completed.")
        result_doc = dict_or_empty(job.get("result"))
        descriptor = (result_doc.get("image_detection_zip") or {})
        storage_name = str(descriptor.get("storage_name") or "")
        exports_root = app_home / "projects" / str(job["project_id"]) / "exports"
        existing_on_disk = False
        if storage_name and Path(storage_name).name == storage_name:
            try:
                cand_p = resolve_within_root(exports_root, storage_name, label="Image-detection ZIP", must_exist=True)
                existing_on_disk = cand_p.is_file() and cand_p.suffix.lower() == ".zip"
            except (PathBoundaryError, OSError):
                existing_on_disk = False
        has_buildable_evidence = bool(
            (isinstance(result_doc.get("assets"), list) and result_doc.get("assets"))
            or (isinstance(result_doc.get("image_detection_assets"), list) and result_doc.get("image_detection_assets"))
            or result_doc.get("image_detection_evidence_ref")
        )
        needs_ondemand_build = bool(
            descriptor.get("on_demand")
            or descriptor.get("lightweight_batch_export")
            or not existing_on_disk
        )
        if needs_ondemand_build and has_buildable_evidence:
            try:
                built_desc = _build_reviewed_image_detection_zip(job_id, f"ondemand-{uuid.uuid4().hex[:8]}")
                descriptor = built_desc
                storage_name = str(built_desc.get("storage_name") or "")
            except Exception:
                logging.getLogger(__name__).debug("On-demand ZIP generation fallback at export-image-zip", exc_info=True)
        if not storage_name or Path(storage_name).name != storage_name:
            raise HTTPException(status_code=404, detail="This inference job has no image-detection ZIP export.")
        try:
            export_path = resolve_within_root(
                exports_root, storage_name, label="Image-detection ZIP", must_exist=True
            )
        except PathBoundaryError as exc:
            raise HTTPException(status_code=404, detail="The registered image-detection ZIP is unavailable.") from exc
        if not export_path.is_file() or export_path.suffix.lower() != ".zip":
            raise HTTPException(status_code=404, detail="The registered image-detection ZIP is unavailable.")
        return FileResponse(
            export_path,
            media_type="application/zip",
            filename=str(descriptor.get("file_name") or f"{job_id[:8]}_images.zip"),
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    def _prepare_reviewed_georeferenced_export(
        job_id: str,
        request: GeoJSONExportRequest,
        *,
        render_issue_jpegs: bool = True,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], Path, str]:
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=409, detail="Georeferenced export is available after inference has completed.")
        stored_assets = list(job["result"].get("assets") or [])
        stored_by_id = {str(asset.get("asset_id")): asset for asset in stored_assets}
        export_assets: list[dict[str, Any]] = []
        seen_asset_ids: set[str] = set()
        for submitted in request.assets:
            asset_id = submitted.asset_id
            if asset_id in seen_asset_ids:
                raise HTTPException(status_code=422, detail=f"Duplicate asset submitted for export: {asset_id}")
            seen_asset_ids.add(asset_id)
            stored = stored_by_id.get(asset_id)
            if stored is None:
                raise HTTPException(status_code=404, detail=f"Asset does not belong to this inference job: {asset_id}")
            if stored.get("coordinate_space") != "georeferenced":
                raise HTTPException(status_code=422, detail="Raw-image pixel detections cannot be exported as geographic vectors.")
            from ..inference import project_ortho_box_to_nearest_raw_frames
            from ..radiometry import (
                is_mechanical_zero_class,
                measure_raw_frame_temperatures,
                mechanical_zero_measurement,
                reconcile_multiframe_glare_temperatures,
            )

            reg_attempts = (
                ((job["result"].get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
                or ((job["result"].get("registration") or {}).get("registration_attempts"))
                or []
            )
            registered_frames = [
                row for row in reg_attempts
                if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
            ]
            run_id_str = str(job.get("run_id") or "")
            db_detections = (
                {str(d["id"]): d for d in store.list_detections(run_id_str, include_retired=False, include_excluded=True)}
                if run_id_str else {}
            )
            stored_detections = {str(item.get("id")): item for item in (stored.get("detections") or [])}
            submitted_detections = []
            for item in submitted.detections:
                original = stored_detections.get(item.id) or db_detections.get(item.id)
                is_manual = str(item.id).startswith("man-")
                if original is None and not is_manual:
                    raise HTTPException(status_code=422, detail=f"Detection does not belong to the selected inference asset: {item.id}")
                base = original or {}
                db_rec = db_detections.get(item.id) or base
                detection_payload = item.model_dump()
                detection_payload["detection_source"] = base.get("detection_source") or ("manual_review" if is_manual else "orthomosaic")
                detection_payload["source_image"] = base.get("source_image") or item.source_image
                detection_payload["review_status"] = db_rec.get("review_status") or item.review_status or "needs_review"
                detection_payload["notes"] = db_rec.get("notes", base.get("notes", ""))
                detection_payload["excluded"] = bool(db_rec.get("excluded", base.get("excluded", False)))
                detection_payload["module_id"] = db_rec.get("module_id", base.get("module_id"))
                detection_payload["module_association"] = db_rec.get("module_association", base.get("module_association"))
                for t_key in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality", "missed_diagnosis", "raw_image_check"):
                    detection_payload[t_key] = db_rec.get(t_key, base.get(t_key))
                near_imgs = list(db_rec.get("nearest_raw_images") or base.get("nearest_raw_images") or [])
                raw_markers = list(db_rec.get("raw_image_markers") or base.get("raw_image_markers") or [])

                orig_poly = (base.get("geometry") or {}).get("polygon") if isinstance(base.get("geometry"), dict) else base.get("polygon")
                orig_cls = db_rec.get("model_index", db_rec.get("class_index", base.get("class_index")))
                poly_changed = (orig_poly != item.polygon) or is_manual or not raw_markers
                if registered_frames and poly_changed:
                    pref = {str(detection_payload["source_image"])} if detection_payload.get("source_image") else set()
                    proj_paths, proj_markers = project_ortho_box_to_nearest_raw_frames(
                        item.polygon, registered_frames, preferred_image_names=pref, top_k=4
                    )
                    if proj_markers:
                        near_imgs = list(proj_paths)
                        raw_markers = list(proj_markers)
                        if not detection_payload.get("source_image"):
                            detection_payload["source_image"] = proj_markers[0].get("image_name")

                if is_mechanical_zero_class(item.class_index):
                    detection_payload.update(mechanical_zero_measurement())
                else:
                    was_mech = (
                        is_mechanical_zero_class(orig_cls)
                        or detection_payload.get("measurement_state") == "mechanical_zero"
                    )
                    if was_mech:
                        for t_key in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality"):
                            detection_payload[t_key] = None
                    need_remeasure = (
                        bool(raw_markers)
                        and (
                            was_mech
                            or detection_payload.get("t_max_c") is None
                            or is_manual
                            or orig_poly != item.polygon
                        )
                    )
                    if need_remeasure:
                        views_tm = []
                        for pm in raw_markers[:2]:
                            if isinstance(pm, dict) and pm.get("inside_frame") and pm.get("image_path") and pm.get("polygon_px"):
                                try:
                                    tm_list = measure_raw_frame_temperatures(
                                        pm["image_path"], [{"class_index": item.class_index, "polygon_px": pm["polygon_px"]}]
                                    )
                                    if tm_list and tm_list[0]:
                                        views_tm.append(tm_list[0])
                                except Exception:
                                    logging.getLogger(__name__).debug("Non-fatal fallback path at line 507", exc_info=True)
                        reconciled = reconcile_multiframe_glare_temperatures(views_tm)
                        if reconciled:
                            detection_payload.update(reconciled)
                    eff_refl_export = str(
                        stored.get("reflectance_map_path")
                        or (job["result"].get("reflectance_map_path"))
                        or ((job.get("request") or {}).get("reflectance_map_path"))
                        or ""
                    ).strip()
                    if eff_refl_export and (
                        was_mech
                        or detection_payload.get("t_max_c") is None
                        or is_manual
                        or orig_poly != item.polygon
                    ) and (not need_remeasure or detection_payload.get("t_max_c") is None):
                        try:
                            from ..inference_paths import resolve_orthomosaic_or_zip_path
                            from ..radiometry import measure_reflectance_map_temperatures
                            tm_refl = measure_reflectance_map_temperatures(
                                resolve_orthomosaic_or_zip_path(eff_refl_export),
                                [{"class_index": item.class_index, "polygon": item.polygon}],
                                ortho_transform=stored.get("transform"),
                                ortho_crs=stored.get("crs_wkt") or stored.get("crs"),
                                ortho_width=int(stored.get("width") or 0) or None,
                                ortho_height=int(stored.get("height") or 0) or None,
                            )
                            if tm_refl and tm_refl[0] and tm_refl[0].get("t_max_c") is not None:
                                detection_payload.update(tm_refl[0])
                        except Exception:
                            logging.getLogger(__name__).debug("Non-fatal fallback path at line 537", exc_info=True)

                detection_payload["nearest_raw_images"] = near_imgs
                detection_payload["raw_image_markers"] = raw_markers
                if not detection_payload["excluded"]:
                    submitted_detections.append(detection_payload)
            export_assets.append({
                "run_id": job.get("run_id") or stored.get("run_id"),
                "measurement_state": stored.get("measurement_state"),
                "source_type": stored.get("source_type"),
                "asset_id": asset_id,
                "asset_path": stored.get("asset_path"),
                "asset_name": stored.get("asset_name"),
                "coordinate_space": stored.get("coordinate_space"),
                "crs": stored.get("crs"),
                "crs_wkt": stored.get("crs_wkt"),
                "transform": stored.get("transform"),
                "width": stored.get("width"),
                "height": stored.get("height"),
                "detections": submitted_detections,
            })

        request_record = job.get("request") or {}
        module_dimension_metadata = {
            "runtime_provider": (job.get("progress") or {}).get("runtime_provider", "unknown"),
            "module_dimensions_enabled": bool(request_record.get("use_module_dimensions", False)),
            "multiple_module_dimensions": bool(request_record.get("multiple_module_dimensions", False)),
            "module_dimensions": request_record.get("module_dimensions", []) or [],
            "module_dimension_unit": "m",
            "module_type": request_record.get("module_type", "other"),
            "module_type_warning": request_record.get("module_type_warning"),
            "module_association_enabled": bool(request_record.get("module_footprints_path")),
            "module_footprints_source": (
                Path(request_record["module_footprints_path"]).name
                if request_record.get("module_footprints_path") else None
            ),
        }
        export_dir = app_home / "projects" / job["project_id"] / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        export_stem = f"{job_id}_{uuid.uuid4().hex[:8]}_reviewed"
        if render_issue_jpegs:
            from contextlib import ExitStack
            from ..config import load_class_map as _load_cm
            from ..export import render_single_issue_marked_jpeg
            from ..filesystem import is_link_or_reparse_point
            from ..ingest import inspect_asset as _inspect_exp_asset
            from ..inference import _open_asset_window_reader as _open_exp_reader
            cmap_j = _load_cm()
            issue_img_dir = export_dir / f"{export_stem}_issue_images"
            raw_decode_cache: dict[str, tuple[Any, bytes | None]] = {}
            for asset_obj in export_assets:
                ortho_ap = Path(str(asset_obj.get("asset_path") or "")).expanduser() if asset_obj.get("asset_path") else None
                with ExitStack() as exp_stack:
                    shared_ortho_reader: tuple[Any, Any, Any] | None = None
                    if ortho_ap is not None and not is_link_or_reparse_point(ortho_ap) and ortho_ap.is_file() and ortho_ap.suffix.casefold() not in {".fff", ".seq"}:
                        try:
                            o_info = _inspect_exp_asset(ortho_ap, calculate_hash=False)
                            o_rw, o_vr = exp_stack.enter_context(_open_exp_reader(ortho_ap, o_info))
                            shared_ortho_reader = (o_info, o_rw, o_vr)
                        except Exception:
                            shared_ortho_reader = None
                    for det_obj in asset_obj["detections"]:
                        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", str(det_obj["id"]))[:72]
                        # HR-101: Attach the 512x512 marked crop of the issue (NOT the full orthomosaic) + nearest raw images with marker!
                        if ortho_ap is not None and not is_link_or_reparse_point(ortho_ap) and ortho_ap.is_file():
                            crop_name = f"{safe_id}_crop.jpg"
                            crop_file = issue_img_dir / crop_name
                            try:
                                render_single_issue_marked_jpeg(
                                    ortho_ap,
                                    {
                                        "detection_id": det_obj["id"],
                                        "class_index": det_obj["class_index"],
                                        "polygon_px": det_obj.get("polygon"),
                                        "marker_px": det_obj.get("marker_px"),
                                        "t_max_c": det_obj.get("t_max_c"),
                                        "delta_t_c": det_obj.get("delta_t_c"),
                                    },
                                    cmap_j,
                                    output_path=crop_file,
                                    crop_to_strip=True,
                                    strip_size=512,
                                    preopened_reader=shared_ortho_reader,
                                )
                                det_obj["issue_crop_image"] = f"{issue_img_dir.name}/{crop_name}"
                            except Exception:
                                logging.debug("Single-issue ortho crop render skipped for %s", det_obj["id"], exc_info=True)
                        marked_names: list[str] = []
                        marked_urls: list[str] = []
                        for s_idx, m in enumerate((det_obj.get("raw_image_markers") or [])[:4], start=1):
                            if not isinstance(m, dict):
                                continue
                            r_path = Path(str(m.get("image_path") or "")).expanduser()
                            if is_link_or_reparse_point(r_path) or not r_path.is_file():
                                continue
                            out_name = f"{safe_id}_raw{s_idx}_{r_path.stem}.jpg"
                            out_file = issue_img_dir / out_name
                            try:
                                if len(raw_decode_cache) >= 16:
                                    raw_decode_cache.pop(next(iter(raw_decode_cache)))
                                render_single_issue_marked_jpeg(
                                    r_path,
                                    {
                                        "detection_id": det_obj["id"],
                                        "class_index": det_obj["class_index"],
                                        "polygon_px": m.get("polygon_px"),
                                        "marker_px": m.get("marker_px"),
                                        "t_max_c": det_obj.get("t_max_c"),
                                        "delta_t_c": det_obj.get("delta_t_c"),
                                    },
                                    cmap_j,
                                    output_path=out_file,
                                    rgb_cache=raw_decode_cache,
                                    crop_to_strip=False,
                                )
                                rel_ref = f"{issue_img_dir.name}/{out_name}"
                                m["issue_marked_image"] = rel_ref
                                marked_names.append(rel_ref)
                                marked_urls.append(f"/api/v1/detect/{job_id}/detections/{det_obj['id']}/issue-raw-image/{s_idx}")
                            except Exception:
                                logging.debug("Single-issue raw JPEG render skipped for %s", det_obj["id"], exc_info=True)
                        det_obj["issue_marked_images"] = marked_names
                        det_obj["issue_marked_image_urls"] = marked_urls
        return job, export_assets, module_dimension_metadata, export_dir, export_stem

    @router.post("/api/v1/detect/{job_id}/export-kml")
    def export_detection_kml(job_id: str, request: GeoJSONExportRequest) -> dict[str, Any]:
        """Export reviewed orthomosaic detections as an OGC KML 2.2 document in WGS84 (`EPSG:4326`)."""
        from ..config import load_class_map
        from ..export import ExportError, _atomic_write_bytes, build_inference_kml

        job, export_assets, module_dimension_metadata, export_dir, export_stem = _prepare_reviewed_georeferenced_export(
            job_id, request, render_issue_jpegs=False
        )
        try:
            cmap = load_class_map()
            kml_text = build_inference_kml(
                export_assets,
                class_map=cmap,
                metadata=module_dimension_metadata,
                document_name=f"SolarPV Detections ({job_id[:12]})",
            )
            kml_bytes = kml_text.encode("utf-8")
            export_path = export_dir / f"{export_stem}.kml"
            _atomic_write_bytes(export_path, kml_bytes)
            feature_count = sum(len(a.get("detections") or []) for a in export_assets)
            store.register_export(
                job["project_id"],
                "kml",
                export_path,
                run_id=job.get("run_id"),
                job_id=job_id,
                sha256=hashlib.sha256(kml_bytes).hexdigest(),
                metadata={
                    "feature_count": feature_count,
                    "coordinate_reference_system": "EPSG:4326",
                    "reviewed": True,
                    "source_job_id": job_id,
                    **module_dimension_metadata,
                },
            )
            return {
                "format": "kml",
                "file_name": "detections.kml",
                "feature_count": feature_count,
                "kml": kml_text,
            }
        except ExportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not save/register KML export: {exc}") from exc

    @router.post("/api/v1/detect/{job_id}/export-geojson")
    def export_detection_geojson(job_id: str, request: GeoJSONExportRequest) -> dict[str, Any]:
        """Export reviewed orthomosaic detections as a compact WGS84 FeatureCollection."""
        from ..config import load_class_map
        from ..export import ExportError, build_inference_geojson

        job, export_assets, module_dimension_metadata, export_dir, export_stem = _prepare_reviewed_georeferenced_export(
            job_id, request, render_issue_jpegs=True
        )
        try:
            cmap = load_class_map()
            from ..batch_feedback import load_calibration
            payload = build_inference_geojson(
                export_assets, class_map=cmap,
                metadata={**(module_dimension_metadata or {}),
                          "confidence_calibration": load_calibration(app_home, str(job.get("project_id") or ""))},
            )
            export_path = export_dir / f"{export_stem}.geojson"
            from ..export import write_geojson_streaming
            _export_nbytes, export_sha256 = write_geojson_streaming(payload, export_path, mode=0o644)
            store.register_export(
                job["project_id"],
                "geojson",
                export_path,
                run_id=job.get("run_id"),
                job_id=job_id,
                sha256=export_sha256,
                metadata={
                    "feature_count": len(payload.get("features", [])),
                    "coordinate_reference_system": "EPSG:4326",
                    "reviewed": True,
                    "source_job_id": job_id,
                    **module_dimension_metadata,
                },
            )
        except ExportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not save/register GeoJSON export: {exc}") from exc
        return payload

    @router.post("/api/v1/detect/{job_id}/project-single-issue")
    def project_single_issue_to_raw(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Project one edited/copied/drawn orthomosaic OBB onto its 2 nearest raw frames."""
        from ..inference import project_ortho_box_to_nearest_raw_frames
        from ..radiometry import measure_raw_frame_temperatures

        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=404, detail="Completed inference job not found.")
        polygon = payload.get("polygon") or []
        reg_attempts = (
            ((job["result"].get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
            or ((job["result"].get("registration") or {}).get("registration_attempts"))
            or []
        )
        registered_frames = [
            row for row in reg_attempts
            if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
        ]
        pref = {str(payload["source_image"])} if payload.get("source_image") else set()
        near_paths, near_markers = project_ortho_box_to_nearest_raw_frames(
            polygon, registered_frames, preferred_image_names=pref, top_k=4
        )
        from ..radiometry import is_mechanical_zero_class, mechanical_zero_measurement, reconcile_multiframe_glare_temperatures
        c_idx_val = payload.get("class_index")
        temps: dict[str, Any] = {}
        if is_mechanical_zero_class(c_idx_val):
            temps = dict(mechanical_zero_measurement())
        elif near_markers:
            views_tm = []
            for pm in near_markers[:2]:
                if pm.get("inside_frame") and pm.get("image_path") and pm.get("polygon_px"):
                    try:
                        tm_list = measure_raw_frame_temperatures(
                            pm["image_path"], [{"class_index": c_idx_val, "polygon_px": pm["polygon_px"]}]
                        )
                        if tm_list and tm_list[0]:
                            views_tm.append(tm_list[0])
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback path at line 748", exc_info=True)
            temps = dict(reconcile_multiframe_glare_temperatures(views_tm))
        if not is_mechanical_zero_class(c_idx_val) and temps.get("t_max_c") is None and polygon:
            eff_refl_proj = str(
                job["result"].get("reflectance_map_path")
                or ((job.get("request") or {}).get("reflectance_map_path"))
                or ""
            ).strip()
            if eff_refl_proj:
                try:
                    from ..inference_paths import resolve_orthomosaic_or_zip_path
                    from ..radiometry import measure_reflectance_map_temperatures
                    geo_asset = next(
                        (a for a in (job["result"].get("assets") or []) if isinstance(a, dict) and a.get("coordinate_space") == "georeferenced"),
                        None,
                    )
                    tm_r = measure_reflectance_map_temperatures(
                        resolve_orthomosaic_or_zip_path(eff_refl_proj),
                        [{"class_index": c_idx_val, "polygon": polygon}],
                        ortho_transform=(geo_asset or {}).get("transform"),
                        ortho_crs=(geo_asset or {}).get("crs_wkt") or (geo_asset or {}).get("crs"),
                        ortho_width=int((geo_asset or {}).get("width") or 0) or None,
                        ortho_height=int((geo_asset or {}).get("height") or 0) or None,
                    )
                    if tm_r and tm_r[0] and tm_r[0].get("t_max_c") is not None:
                        temps = dict(tm_r[0])
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback path at line 775", exc_info=True)
        return {
            "nearest_raw_images": list(near_paths),
            "raw_image_markers": list(near_markers),
            **temps,
        }

    @router.get("/api/v1/detect/{job_id}/detections/{detection_id}/issue-raw-image/{slot}")
    def get_single_issue_marked_raw_image(job_id: str, detection_id: str, slot: int):
        """Render ONLY the requested detection onto its requested registered raw image."""
        from fastapi.responses import Response
        from ..config import load_class_map
        from ..export import render_single_issue_marked_jpeg

        if not (1 <= int(slot) <= 8):
            raise HTTPException(status_code=422, detail="Slot must be between 1 and 8.")
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        run_id_str = str(job.get("run_id") or "")
        rows = store.list_detections_by_ids(run_id_str, [detection_id]) if run_id_str else []
        if not rows:
            raise HTTPException(status_code=404, detail="Detection not found.")
        det = rows[0]
        markers = list(det.get("raw_image_markers") or [])
        if not markers and isinstance(job.get("result"), dict):
            from ..inference import project_ortho_box_to_nearest_raw_frames
            reg_attempts = (
                ((job["result"].get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
                or ((job["result"].get("registration") or {}).get("registration_attempts"))
                or []
            )
            registered_frames = [
                row for row in reg_attempts
                if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
            ]
            geom = dict_or_empty(det.get("geometry"))
            poly = geom.get("polygon") or det.get("polygon") or []
            if registered_frames and poly:
                _, proj_m = project_ortho_box_to_nearest_raw_frames(poly, registered_frames, top_k=4)
                markers = list(proj_m)
        if len(markers) < slot:
            raise HTTPException(status_code=404, detail=f"No raw image slot {slot} for {detection_id}.")
        m = markers[slot - 1]
        from ..filesystem import is_link_or_reparse_point
        raw_path = Path(str(m.get("image_path") or "")).expanduser()
        if is_link_or_reparse_point(raw_path) or not raw_path.is_file():
            raise HTTPException(status_code=404, detail="Source raw image is unavailable on disk.")
        jpeg_bytes = render_single_issue_marked_jpeg(
            raw_path,
            {
                "detection_id": detection_id,
                "class_index": det.get("class_index", det.get("model_index", 0)),
                "polygon_px": m.get("polygon_px"),
                "marker_px": m.get("marker_px"),
                "t_max_c": det.get("t_max_c"),
                "delta_t_c": det.get("delta_t_c"),
            },
            load_class_map(),
            crop_to_strip=False,
        )
        return Response(content=jpeg_bytes, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.get("/api/v1/detect/{job_id}/export-yolo-dataset", response_model=None)
    def export_reviewed_yolo_dataset_zip(job_id: str) -> Any:
        """Package 1024x1024 PNG tiles (or full raw frames), YOLO-OBB .txt labels, and data.yaml for all reviewed detections."""
        import io
        import zipfile
        from starlette.background import BackgroundTask
        from PIL import Image
        from shapely.geometry import Polygon, box as make_box
        from ..config import canonical_class_taxonomy
        from ..dataset_builder import _components_for_tile, _fit_inbounds_obb_corners
        from ..inference import _open_asset_window_reader, _pad_tile, _to_rgb_uint8
        from ..ingest import inspect_asset
        from ..tiling import make_tile_windows

        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference" or job.get("status") != "completed":
            raise HTTPException(status_code=404, detail="Completed inference job not found.")
        run_id_str = str(job.get("run_id") or "")
        project_id = str(job.get("project_id") or "")
        result_doc = dict_or_empty(job.get("result"))
        assets = [a for a in (result_doc.get("assets") or []) if isinstance(a, dict) and not a.get("detail_only")]
        if not assets:
            raise HTTPException(status_code=422, detail="This run contains no exportable image/orthomosaic assets.")

        all_dets = store.list_detections(run_id_str, limit=50000, include_retired=False, include_excluded=False)
        active_dets = [d for d in all_dets if str(d.get("review_status") or "") != "rejected"]
        if not active_dets:
            raise HTTPException(status_code=422, detail="No non-rejected, non-excluded detections remain to export.")

        taxonomy = canonical_class_taxonomy()
        tax_classes = sorted(taxonomy["classes"], key=lambda item: int(item["model_index"]))
        idx_to_name = {int(c["model_index"]): str(c["name"]) for c in tax_classes}
        names_yaml = "\n".join(f"  {int(c['model_index'])}: {json.dumps(c['name'], ensure_ascii=False)}" for c in tax_classes)
        from ..module_types import (
            MODULE_TYPE_EXCLUDED_CLASS_NAMES,
            consolidate_class_index_for_technology,
            normalize_module_type,
            resolve_technology_class_consolidation,
        )
        raw_mod_type = str((job.get("request") or {}).get("module_type") or result_doc.get("module_type") or "other")
        try:
            mod_type = normalize_module_type(raw_mod_type, allow_mixed=True)
        except ValueError:
            mod_type = "other"
        yaml_mod_type = "other" if mod_type == "mixed" else mod_type
        excluded_cls_export = sorted(MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(yaml_mod_type, frozenset()))
        excluded_cls_set = set(excluded_cls_export)
        consolidate_on = bool((job.get("request") or {}).get("consolidate_technology_classes", True))

        dets_by_asset: dict[str, list[dict[str, Any]]] = {}
        for d in active_dets:
            ap = str(d.get("asset_path") or "").strip()
            if ap:
                try:
                    ap_key = str(Path(ap).expanduser().resolve())
                except Exception:
                    ap_key = ap
                dets_by_asset.setdefault(ap_key, []).append(d)

        export_dir = app_home / "projects" / project_id / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        zip_name = f"reviewed_yolo_dataset_{job_id[:10]}_{uuid.uuid4().hex[:6]}.zip"
        zip_path = export_dir / zip_name

        tiles_written = 0
        labels_written = 0
        classes_used: set[str] = set()
        manifest_tiles: list[dict[str, Any]] = []

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for asset_idx, asset_rec in enumerate(assets):
                raw_ap = str(asset_rec.get("asset_path") or "").strip()
                if not raw_ap:
                    continue
                ap_path = Path(raw_ap).expanduser()
                if not ap_path.is_file():
                    continue
                ap_resolved = str(ap_path.resolve())
                asset_dets = dets_by_asset.get(ap_resolved, [])
                if not asset_dets:
                    continue
                info = inspect_asset(ap_path, calculate_hash=False)
                W, H = int(info.width or 0), int(info.height or 0)
                if W < 1 or H < 1:
                    continue
                stem = re.sub(r"[^A-Za-z0-9._-]+", "_", ap_path.stem) or f"asset_{asset_idx:02d}"

                if info.kind == "image" and max(W, H) <= 1536:
                    lines: list[str] = []
                    for d in asset_dets:
                        raw_c_idx = int(d.get("model_index", d.get("class_index", 0)))
                        if idx_to_name.get(raw_c_idx) in excluded_cls_set:
                            continue
                        c_idx = consolidate_class_index_for_technology(raw_c_idx, yaml_mod_type, consolidate=consolidate_on)
                        geom = dict_or_empty(d.get("geometry"))
                        pts = geom.get("polygon") or d.get("polygon") or []
                        if len(pts) != 4:
                            continue
                        norm_vals = []
                        for px, py in pts:
                            norm_vals.extend((
                                f"{min(1.0, max(0.0, float(px) / W)):.6f}",
                                f"{min(1.0, max(0.0, float(py) / H)):.6f}",
                            ))
                        lines.append(f"{c_idx} " + " ".join(norm_vals))
                        classes_used.add(idx_to_name.get(c_idx, f"class_{c_idx}"))
                    if lines:
                        img_member = f"images/{stem}{ap_path.suffix.lower()}"
                        lbl_member = f"labels/{stem}.txt"
                        zf.write(ap_path, img_member)
                        zf.writestr(lbl_member, "\n".join(lines) + "\n")
                        tiles_written += 1
                        labels_written += len(lines)
                        manifest_tiles.append({"image": img_member, "label": lbl_member, "labels": len(lines)})
                    continue

                tile_w, tile_h = 1024, 1024
                windows = make_tile_windows(W, H, overlap_fraction=0.20, tile_width=tile_w, tile_height=tile_h)
                det_polys: list[tuple[int, str, Polygon]] = []
                for d in asset_dets:
                    raw_c_idx = int(d.get("model_index", d.get("class_index", 0)))
                    if idx_to_name.get(raw_c_idx) in excluded_cls_set:
                        continue
                    c_idx = consolidate_class_index_for_technology(raw_c_idx, yaml_mod_type, consolidate=consolidate_on)
                    c_name = idx_to_name.get(c_idx, f"class_{c_idx}")
                    geom = dict_or_empty(d.get("geometry"))
                    pts = geom.get("polygon") or d.get("polygon") or []
                    if len(pts) >= 3:
                        p_obj = Polygon([(float(p[0]), float(p[1])) for p in pts])
                        if p_obj.is_valid and p_obj.area >= 2.0:
                            det_polys.append((c_idx, c_name, p_obj))
                if not det_polys:
                    continue

                from ..tiling import TileWindow
                covered_det_indices: set[int] = set()
                used_offsets: set[tuple[int, int]] = {(w.x_off, w.y_off) for w in windows}

                def _eval_and_write_win(win: TileWindow, read_window_fn, val_range) -> bool:
                    nonlocal tiles_written, labels_written
                    te = make_box(win.x_off, win.y_off, win.x_off + win.width, win.y_off + win.height)
                    lines_w: list[str] = []
                    emitted_polys: list[Polygon] = []
                    partial_polys: list[Polygon] = []
                    win_covered: list[int] = []
                    for d_i, (c_idx, c_name, p_obj) in enumerate(det_polys):
                        if not p_obj.intersects(te):
                            continue
                        comps, unsafe = _components_for_tile(
                            p_obj, c_name, te, min_area_px=4.0, source_width=W, source_height=H
                        )
                        if unsafe:
                            p_clip = p_obj.intersection(te)
                            if not p_clip.is_empty and p_clip.area > 0.5:
                                partial_polys.append(p_clip)
                            continue
                        emitted_this = False
                        for comp in comps:
                            corners = _fit_inbounds_obb_corners(
                                comp, float(win.x_off), float(win.y_off),
                                float(win.x_off + win.width), float(win.y_off + win.height), min_area_px=4.0
                            )
                            if corners and len(corners) == 4:
                                n_coords = []
                                for px, py in corners:
                                    n_coords.extend((
                                        f"{min(1.0, max(0.0, (px - win.x_off) / win.tile_width)):.6f}",
                                        f"{min(1.0, max(0.0, (py - win.y_off) / win.tile_height)):.6f}",
                                    ))
                                lines_w.append(f"{c_idx} " + " ".join(n_coords))
                                emitted_polys.append(Polygon(corners))
                                classes_used.add(c_name)
                                emitted_this = True
                        if emitted_this:
                            win_covered.append(d_i)
                    if not lines_w:
                        return False
                    mask_boxes: list[tuple[int, int, int, int]] = []
                    for pp in partial_polys:
                        if any(ep.intersects(pp) and float(ep.intersection(pp).area) > 1.0 for ep in emitted_polys):
                            return False
                        pbx0, pby0, pbx1, pby1 = pp.bounds
                        mx0 = max(0, int(pbx0 - win.x_off) - 2)
                        my0 = max(0, int(pby0 - win.y_off) - 2)
                        mx1 = min(win.width, int(pbx1 - win.x_off) + 3)
                        my1 = min(win.height, int(pby1 - win.y_off) + 3)
                        if mx1 > mx0 and my1 > my0:
                            mask_boxes.append((mx0, my0, mx1, my1))
                    raw_arr, valid_arr = read_window_fn(win.x_off, win.y_off, win.width, win.height)
                    tile_rgb = _to_rgb_uint8(raw_arr, valid_arr, value_range=val_range, channel_first=(info.kind == "raster"))
                    if mask_boxes:
                        tile_rgb = tile_rgb.copy()
                        for mx0, my0, mx1, my1 in mask_boxes:
                            tile_rgb[my0:my1, mx0:mx1] = 0
                    padded = _pad_tile(tile_rgb, win)
                    png_buf = io.BytesIO()
                    Image.fromarray(padded).save(png_buf, format="PNG", compress_level=1)
                    t_stem = f"{stem}_{win.tile_id}"
                    img_member = f"images/{t_stem}.png"
                    lbl_member = f"labels/{t_stem}.txt"
                    zf.writestr(img_member, png_buf.getvalue())
                    zf.writestr(lbl_member, "\n".join(lines_w) + "\n")
                    tiles_written += 1
                    labels_written += len(lines_w)
                    covered_det_indices.update(win_covered)
                    manifest_tiles.append({"tile_id": win.tile_id, "image": img_member, "label": lbl_member, "labels": len(lines_w)})
                    return True

                with _open_asset_window_reader(ap_path, info) as (read_window, value_range):
                    for win in windows:
                        _eval_and_write_win(win, read_window, value_range)
                    # Centered seam-recovery windows for any single-module box straddling an internal grid seam
                    for d_i, (_c_idx, _c_name, p_obj) in enumerate(det_polys):
                        if d_i in covered_det_indices:
                            continue
                        bx0, by0, bx1, by1 = p_obj.bounds
                        if (bx1 - bx0) > tile_w or (by1 - by0) > tile_h:
                            continue
                        cx_d, cy_d = 0.5 * (bx0 + bx1), 0.5 * (by0 + by1)
                        rx = int(round(max(0.0, min(float(max(0, W - tile_w)), cx_d - 0.5 * tile_w))))
                        ry = int(round(max(0.0, min(float(max(0, H - tile_h)), cy_d - 0.5 * tile_h))))
                        if (rx, ry) in used_offsets:
                            continue
                        rw = min(tile_w, W - rx)
                        rh = min(tile_h, H - ry)
                        if rw < 1 or rh < 1:
                            continue
                        rec_win = TileWindow(
                            tile_id=f"c{d_i:04d}", x_off=rx, y_off=ry, width=rw, height=rh,
                            tile_width=tile_w, tile_height=tile_h,
                            pad_right=max(0, tile_w - rw), pad_bottom=max(0, tile_h - rh),
                            source_width=W, source_height=H,
                        )
                        if _eval_and_write_win(rec_win, read_window, value_range):
                            used_offsets.add((rx, ry))

            if tiles_written == 0:
                raise HTTPException(status_code=422, detail="No valid labelled tiles could be generated from the active detections.")

            remapped_cls_export: list[str] = []
            if consolidate_on and yaml_mod_type in {"crystalline_silicon", "thin_film"}:
                _t_cls, _s_cls = resolve_technology_class_consolidation(yaml_mod_type)
                remapped_cls_export = sorted((set(_s_cls) - set(excluded_cls_export)) - classes_used)
            zf.writestr(
                "data.yaml",
                f"# Reviewed YOLO26-OBB Dataset exported from Detect & Review (job {job_id})\n"
                f"path: .\nmodule_type: {json.dumps(yaml_mod_type)}\n"
                f"known_absent_classes: {json.dumps(excluded_cls_export)}\n"
                f"remapped_absent_classes: {json.dumps(remapped_cls_export)}\n"
                f"train: images\nval: images\nnc: {len(tax_classes)}\nnames:\n{names_yaml}\n",
            )
            zf.writestr(
                "export_manifest.json",
                json.dumps({
                    "source": "detect_and_review_yolo_export",
                    "job_id": job_id,
                    "run_id": run_id_str,
                    "tiles_written": tiles_written,
                    "positive_label_instances": labels_written,
                    "classes_used": sorted(classes_used),
                    "tiles": manifest_tiles,
                }, indent=2) + "\n",
            )

        return FileResponse(
            zip_path,
            media_type="application/zip",
            filename=zip_name,
            headers={"Cache-Control": "no-store"},
            background=BackgroundTask(lambda: Path(zip_path).unlink(missing_ok=True)),
        )

    def _resolve_verified_rag_project_id(raw_project_id: Any, http_request: Request | None = None) -> str:
        from ..auth import tenant_allows_project
        principal = getattr(getattr(http_request, "state", None), "principal", None) if http_request is not None else None
        p_tenant = str(getattr(principal, "tenant_id", "default") or "default").strip() or "default"
        supplied = str(raw_project_id).strip() if raw_project_id is not None else ""
        if not supplied:
            if principal is not None and p_tenant != "default":
                raise HTTPException(status_code=403, detail="Explicit tenant-owned project_id is required in hosted multi-tenant mode.")
            return str((store.ensure_default_project() or {}).get("id") or "default")
        if supplied == "default":
            if principal is not None and p_tenant != "default":
                raise HTTPException(status_code=403, detail="Access denied: default project belongs to a different tenant.")
            return "default"
        proj = store.get_project(supplied)
        if not proj:
            raise HTTPException(status_code=404, detail="Unknown project_id for VLM RAG rules.")
        if not tenant_allows_project(principal, proj):
            raise HTTPException(status_code=403, detail="Access denied: RAG project belongs to a different tenant.")
        return str(proj["id"])

    @router.get("/api/v1/vlm/rag/rules")
    def list_vlm_rag_rules(http_request: Request, project_id: str | None = None) -> dict[str, Any]:
        """List built-in IEC TS 62446-3 rules + custom project Site SOP rules used for VLM RAG triage."""
        from ..hybrid_pipeline import HybridRAGStore
        pid = _resolve_verified_rag_project_id(project_id, http_request)
        try:
            rules = HybridRAGStore(app_home).list_rules(pid, strict=True)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"project_id": pid, "count": len(rules), "rules": rules}

    @router.post("/api/v1/vlm/rag/rules")
    def add_vlm_rag_rule(payload: dict[str, Any], http_request: Request) -> dict[str, Any]:
        """Create or update a project-specific Site SOP / IEC RAG rule for VLM triage."""
        from ..hybrid_pipeline import HybridRAGStore
        pid = _resolve_verified_rag_project_id(payload.get("project_id"), http_request)
        try:
            saved = HybridRAGStore(app_home).upsert_rule(
                pid,
                title=str(payload.get("title") or ""),
                guidance=str(payload.get("guidance") or ""),
                classes=list(payload.get("classes") or []),
                standard=str(payload.get("standard") or "Site SOP"),
                rule_id=str(payload.get("rule_id")) if payload.get("rule_id") else None,
            )
            return {"status": "saved", "project_id": pid, "rule": saved}
        except ValueError as exc:
            code = 409 if "malformed or unreadable" in str(exc) else 422
            raise HTTPException(status_code=code, detail=str(exc)) from exc

    @router.delete("/api/v1/vlm/rag/rules/{rule_id}")
    def remove_vlm_rag_rule(rule_id: str, http_request: Request, project_id: str | None = None) -> dict[str, Any]:
        """Delete a custom Site SOP RAG rule."""
        from ..hybrid_pipeline import HybridRAGStore
        pid = _resolve_verified_rag_project_id(project_id, http_request)
        try:
            deleted = HybridRAGStore(app_home).delete_rule(pid, rule_id)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"deleted": deleted, "rule_id": rule_id}

    @router.get("/api/v1/vlm/sft-packages")
    def list_saved_vlm_sft_packages() -> dict[str, Any]:
        """List persistent VLM LoRA SFT + RAG packages saved on disk under <SOLARPV_HOME>/vlm_sft_packages."""
        from ..filesystem import is_link_or_reparse_point

        pid = str((store.ensure_default_project() or {}).get("id") or "default")
        pkg_dir = (app_home / "vlm_sft_packages" / pid).resolve(strict=False)
        packages: list[dict[str, Any]] = []
        if pkg_dir.is_dir() and not is_link_or_reparse_point(pkg_dir):
            for p in sorted(pkg_dir.glob("*.zip"), key=lambda item: item.stat().st_mtime, reverse=True)[:50]:
                if p.is_file() and not is_link_or_reparse_point(p):
                    st = p.stat()
                    packages.append({
                        "file_name": p.name,
                        "path": str(p.resolve(strict=False)),
                        "size_bytes": int(st.st_size),
                        "modified_epoch": float(st.st_mtime),
                    })
        return {
            "project_id": pid,
            "folder_path": str(pkg_dir),
            "count": len(packages),
            "packages": packages,
        }

    @router.get("/api/v1/vlm/export-sft-rag", response_model=None)
    def download_vlm_sft_and_rag_zip(job_id: str | None = None, include_needs_review: bool = False) -> Any:
        """Save & download VLM LoRA fine-tuning JSONL + padded thermal crops + IEC/Site RAG corpus + train_vlm_lora.py."""
        from ..hybrid_pipeline import export_vlm_sft_and_rag_package

        pid = str((store.ensure_default_project() or {}).get("id") or "default")
        if job_id:
            j = store.get_job(job_id)
            if j and j.get("project_id"):
                pid = str(j["project_id"])
        try:
            zip_out = export_vlm_sft_and_rag_package(
                store=store,
                app_home=app_home,
                project_id=pid,
                job_id=job_id,
                include_needs_review=bool(include_needs_review),
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not export VLM SFT + RAG package: {exc}") from exc
        resp_headers: dict[str, str] = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if os.environ.get("SOLARPV_DEPLOY_MODE", "desktop").strip().lower() != "hosted":
            resp_headers["X-SolarPV-Saved-Path"] = str(zip_out.resolve(strict=False))
        return FileResponse(
            zip_out,
            media_type="application/zip",
            filename=zip_out.name,
            headers=resp_headers,
        )

    return router
