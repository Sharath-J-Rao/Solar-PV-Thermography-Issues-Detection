"""Persisted job retrieval and lifecycle routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ..job_lifecycle import JobLifecycleError, JobLifecycleService
from ..response_schemas import JobLifecycleResponse


def build_router(service: JobLifecycleService) -> APIRouter:
    router = APIRouter(tags=["jobs"])

    def invoke(operation, job_id: str) -> dict[str, Any]:
        try:
            return operation(job_id)
        except JobLifecycleError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.get("/api/v1/jobs/{job_id}")
    def get_persisted_job(job_id: str) -> dict[str, Any]:
        return invoke(service.get_job, job_id)

    @router.post("/api/v1/jobs/{job_id}/pause", response_model=JobLifecycleResponse)
    def pause_training_job(job_id: str) -> dict[str, Any]:
        return invoke(service.pause, job_id)

    @router.post("/api/v1/jobs/{job_id}/resume", response_model=JobLifecycleResponse)
    def resume_training_job(job_id: str) -> dict[str, Any]:
        return invoke(service.resume, job_id)

    @router.post("/api/v1/jobs/{job_id}/cancel", response_model=JobLifecycleResponse)
    def cancel_persisted_job(job_id: str) -> dict[str, Any]:
        return invoke(service.cancel, job_id)

    return router
