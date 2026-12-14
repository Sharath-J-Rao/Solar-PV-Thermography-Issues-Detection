"""Reviewed image-detection ZIP refresh/download and GeoJSON export routes."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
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
            raise StoreError("This inference run has no persisted source-image evidence for ZIP regeneration.")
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
                        item["class_name"] = class_info["name"]
                        item["class_display_name"] = class_info["display_name"]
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
        if (not isinstance(image_assets, list) or not image_assets) and not evidence_ref:
            raise HTTPException(status_code=409, detail="This inference run has no persisted source-image evidence for ZIP regeneration.")
        if not source_root_value:
            raise HTTPException(status_code=409, detail="This inference run has no source folder for ZIP regeneration.")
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
        descriptor = ((job.get("result") or {}).get("image_detection_zip") or {})
        storage_name = str(descriptor.get("storage_name") or "")
        if not storage_name or Path(storage_name).name != storage_name:
            raise HTTPException(status_code=404, detail="This inference job has no image-detection ZIP export.")
        exports_root = app_home / "projects" / str(job["project_id"]) / "exports"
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

    @router.post("/api/v1/detect/{job_id}/export-geojson")
    def export_detection_geojson(job_id: str, request: GeoJSONExportRequest) -> dict[str, Any]:
        """Export reviewed orthomosaic detections as a compact WGS84 FeatureCollection."""
        from ..config import load_class_map
        from ..export import ExportError, build_inference_geojson

        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=409, detail="GeoJSON export is available after inference has completed.")
        stored_assets = list(job["result"].get("assets") or [])

        stored_by_id = {str(asset.get("asset_id")): asset for asset in stored_assets}
        export_assets: list[dict[str, Any]] = []
        seen_asset_ids: set[str] = set()
        for submitted in request.assets:
            asset_id = submitted.asset_id
            if asset_id in seen_asset_ids:
                raise HTTPException(status_code=422, detail=f"Duplicate asset submitted for GeoJSON export: {asset_id}")
            seen_asset_ids.add(asset_id)
            stored = stored_by_id.get(asset_id)
            if stored is None:
                raise HTTPException(status_code=404, detail=f"Asset does not belong to this inference job: {asset_id}")
            if stored.get("coordinate_space") != "georeferenced":
                raise HTTPException(status_code=422, detail="Raw-image pixel detections cannot be exported as geographic GeoJSON.")
            stored_detections = {str(item.get("id")): item for item in (stored.get("detections") or [])}
            submitted_detections = []
            for item in submitted.detections:
                original = stored_detections.get(item.id)
                if original is None:
                    raise HTTPException(status_code=422, detail=f"Detection does not belong to the selected inference asset: {item.id}")
                detection_payload = item.model_dump()
                detection_payload["detection_source"] = original.get("detection_source")
                detection_payload["source_image"] = original.get("source_image")
                detection_payload["review_status"] = original.get("review_status", "needs_review")
                detection_payload["notes"] = original.get("notes", "")
                detection_payload["excluded"] = bool(original.get("excluded", False))
                detection_payload["module_id"] = original.get("module_id")
                detection_payload["module_association"] = original.get("module_association")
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
                "transform": stored.get("transform"),
                "width": stored.get("width"),
                "height": stored.get("height"),
                "detections": submitted_detections,
            })

        try:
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
            payload = build_inference_geojson(
                export_assets, class_map=load_class_map(), metadata=module_dimension_metadata
            )
            export_dir = app_home / "projects" / job["project_id"] / "exports"
            export_dir.mkdir(parents=True, exist_ok=True)
            export_path = export_dir / f"{job_id}_{uuid.uuid4().hex[:8]}_reviewed.geojson"
            temp_path = export_path.with_suffix(export_path.suffix + ".tmp")
            export_bytes = (json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
            temp_path.write_bytes(export_bytes)
            os.replace(temp_path, export_path)
            export_sha256 = hashlib.sha256(export_bytes).hexdigest()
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

    return router
