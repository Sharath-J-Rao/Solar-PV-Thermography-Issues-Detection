"""Persisted job retrieval and lifecycle routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..job_lifecycle import JobLifecycleError, JobLifecycleService
from ..response_schemas import JobLifecycleResponse


def build_router(service: JobLifecycleService, *, on_manual_intervention=None) -> APIRouter:
    """Execute build router."""
    router = APIRouter(tags=["jobs"])

    def invoke(operation, job_id: str) -> dict[str, Any]:
        try:
            return operation(job_id)
        except JobLifecycleError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.get("/api/v1/jobs")
    def list_persisted_jobs(
        kind: str | None = Query(default=None, max_length=64),
        status: str | None = Query(default=None, max_length=64),
        project_id: str | None = Query(default=None, max_length=128),
        limit: int = Query(default=50, ge=1, le=250),
    ) -> dict[str, Any]:
        store = service.store
        projs = store.list_projects()
        if project_id:
            projs = [p for p in projs if str(p.get("id")) == project_id]
        kind_low = kind.strip().lower() if kind and kind.strip() else None
        status_low = status.strip().lower() if status and status.strip() else None
        items: list[dict[str, Any]] = []
        for proj in projs[:12]:
            for j in store.list_project_records(str(proj["id"]), "jobs"):
                if kind_low and str(j.get("kind") or "").lower() != kind_low:
                    continue
                if status_low and str(j.get("status") or "").lower() != status_low:
                    continue
                items.append(j)
        items.sort(key=lambda r: str(r.get("updated_at") or r.get("created_at") or ""), reverse=True)
        trimmed = items[:limit]
        return {"jobs": trimmed, "count": len(trimmed)}

    @router.get("/api/v1/jobs/{job_id}")
    def get_persisted_job(job_id: str) -> dict[str, Any]:
        return invoke(service.get_job, job_id)

    @router.post("/api/v1/jobs/{job_id}/pause", response_model=JobLifecycleResponse)
    def pause_training_job(job_id: str) -> dict[str, Any]:
        res = invoke(service.pause, job_id)
        if callable(on_manual_intervention):
            on_manual_intervention(f"Operator paused job {job_id[:10]}.")
        return res

    @router.post("/api/v1/jobs/{job_id}/resume", response_model=JobLifecycleResponse)
    def resume_training_job(job_id: str) -> dict[str, Any]:
        return invoke(service.resume, job_id)

    @router.post("/api/v1/jobs/{job_id}/cancel", response_model=JobLifecycleResponse)
    def cancel_persisted_job(job_id: str) -> dict[str, Any]:
        res = invoke(service.cancel, job_id)
        if callable(on_manual_intervention):
            on_manual_intervention(f"Operator cancelled job {job_id[:10]}.")
        return res

    return router
