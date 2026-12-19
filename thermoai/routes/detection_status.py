"""Read-only inference status, result and project-pattern endpoints."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response


def build_router(*, store: Any, app_home: Path, vlm_review_ledger: Any) -> APIRouter:
    """Provide the existing detection status contracts without API-local closures."""
    router = APIRouter()

    @router.get("/api/v1/detect/{job_id}/summary")
    def get_detection_job_summary(job_id: str) -> dict[str, Any]:
        """Return a compact review bootstrap payload without detection polygons."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        return persisted

    @router.get("/api/v1/detect/{job_id}/vlm-patterns")
    def list_project_vlm_patterns(job_id: str) -> dict[str, Any]:
        """Return saved visual reference patterns for this run's project/site."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference" or persisted.get("status") != "completed":
            raise HTTPException(status_code=404, detail="Completed inference job not found.")
        try:
            patterns = vlm_review_ledger.list_patterns(str(persisted.get("project_id") or ""), limit=100)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Project visual pattern memory is unavailable: {exc}") from exc
        return {"job_id": job_id, "project_id": persisted.get("project_id"),
                "pattern_count": len(patterns), "patterns": patterns}

    @router.delete("/api/v1/detect/{job_id}/vlm-patterns/{pattern_id}")
    def delete_project_vlm_pattern(job_id: str, pattern_id: str) -> dict[str, Any]:
        """Remove a saved visual reference pattern from this run's project library."""
        from ..vlm_review import VLMReviewError
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        try:
            removed = vlm_review_ledger.delete_pattern(str(persisted.get("project_id") or ""), pattern_id)
        except VLMReviewError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not removed:
            raise HTTPException(status_code=404, detail="Visual pattern not found in this project.")
        return {"deleted": True, "job_id": job_id, "pattern_id": pattern_id}


    @router.get("/api/v1/detect/{job_id}")
    def get_detection_job(job_id: str) -> dict[str, Any]:
        persisted = store.get_job(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        result = persisted.get("result")
        if isinstance(result, dict) and result.get("image_detection_evidence_ref") and not result.get("image_detection_assets"):
            try:
                from ..inference_evidence import read_image_detection_evidence
                result["image_detection_assets"] = read_image_detection_evidence(
                    app_home, str(persisted.get("project_id") or ""), job_id,
                    str(result["image_detection_evidence_ref"]),
                )
            except Exception as evidence_exc:
                raise HTTPException(status_code=409, detail=f"Source-image evidence could not be restored: {evidence_exc}") from evidence_exc
        return persisted

    @router.get("/api/v1/detect/{job_id}/detections/{detection_id}/crop")
    def get_detection_crop(job_id: str, detection_id: str) -> Response:
        """Return a 20%-padded JPEG crop of a single detection for linked VLM inspection."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        run_id = str((persisted.get("result") or {}).get("run_id") or persisted.get("run_id") or "")
        if not run_id:
            raise HTTPException(status_code=404, detail="Inference run not found for this job.")
        rows = store.list_detections_by_ids(run_id, [detection_id])
        if not rows:
            raise HTTPException(status_code=404, detail="Detection not found.")
        row = rows[0]
        asset_path = str(row.get("asset_path") or "")
        geometry = row.get("geometry") if isinstance(row.get("geometry"), dict) else {"polygon": row.get("polygon")}
        try:
            from ..vlm_review import VLMReviewError, encode_crop_jpeg_bytes
            jpeg_bytes, _bounds = encode_crop_jpeg_bytes(asset_path, geometry)
        except VLMReviewError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return Response(content=jpeg_bytes, media_type="image/jpeg")

    @router.get("/api/v1/detect/{job_id}/status")
    def get_detection_job_status(job_id: str) -> dict[str, Any]:
        """Return progress without parsing the potentially large result payload."""
        persisted = store.get_job_status(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        return persisted

    @router.post("/api/v1/detect/history/prune")
    def prune_detection_history(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        """Clear stale finished inference job history while preserving active and annotated runs."""
        body = payload or {}
        clear_all = bool(body.get("clear_all", False))
        raw_older = body.get("older_than_hours", None if clear_all else 12.0)
        older_than_hours: float | None = None
        if raw_older is not None:
            try:
                older_than_hours = float(raw_older)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="older_than_hours must be numeric.") from exc
            if older_than_hours < 0 or older_than_hours > 87600:
                raise HTTPException(status_code=422, detail="older_than_hours must be between 0 and 87600.")
        keep_ids = {str(x).strip() for x in (body.get("keep_job_ids") or []) if str(x).strip()}
        project = store.ensure_default_project()
        try:
            return store.prune_inference_jobs(
                project["id"],
                older_than_hours=older_than_hours,
                clear_all=clear_all,
                keep_job_ids=keep_ids,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
