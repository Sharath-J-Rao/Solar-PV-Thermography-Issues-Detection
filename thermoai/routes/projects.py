"""Project and run registry routes with explicit store injection."""
from __future__ import annotations

import csv
import io
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from ..schemas import CreateProjectRequest, CreateRunRequest
from ..store import StoreError


def build_router(store: Any) -> APIRouter:
    router = APIRouter(tags=["projects"])

    @router.get("/api/v1/projects")
    def list_projects() -> list[dict[str, Any]]:
        return store.list_projects()

    @router.post("/api/v1/projects", status_code=201)
    def create_project(request: CreateProjectRequest) -> dict[str, Any]:
        try:
            return store.create_project(request.name, request.settings)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def list_records(project_id: str, collection: str) -> list[dict[str, Any]]:
        try:
            return store.list_project_records(project_id, collection)
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/api/v1/projects/{project_id}/datasets")
    def list_project_datasets(project_id: str) -> list[dict[str, Any]]:
        return list_records(project_id, "datasets")

    @router.get("/api/v1/projects/{project_id}/models")
    def list_project_models(project_id: str) -> list[dict[str, Any]]:
        return list_records(project_id, "models")

    @router.get("/api/v1/projects/{project_id}/runs")
    def list_project_runs(project_id: str) -> list[dict[str, Any]]:
        return list_records(project_id, "runs")

    @router.get("/api/v1/projects/{project_id}/jobs")
    def list_project_jobs(project_id: str) -> list[dict[str, Any]]:
        return list_records(project_id, "jobs")

    @router.get("/api/v1/projects/{project_id}/run-datasets")
    def list_project_run_datasets(project_id: str) -> list[dict[str, Any]]:
        return list_records(project_id, "run_datasets")

    @router.get("/api/v1/projects/{project_id}/exports")
    def list_project_exports(project_id: str) -> list[dict[str, Any]]:
        return list_records(project_id, "exports")

    @router.get("/api/v1/projects/{project_id}/summary")
    def get_project_summary(project_id: str) -> dict[str, Any]:
        try:
            return store.get_project_summary(project_id)
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/api/v1/projects/{project_id}/report")
    def download_project_report(
        project_id: str,
        format: Literal["json", "csv"] = Query(default="json"),
    ) -> Response:
        try:
            summary = store.get_project_summary(project_id)
            runs = store.list_project_records(project_id, "runs")
            jobs = store.list_project_records(project_id, "jobs")
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        if format == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["run_id", "mode", "status", "created_at", "detection_count"])
            for run in runs:
                writer.writerow([
                    run.get("id", ""),
                    run.get("mode", ""),
                    run.get("status", ""),
                    run.get("created_at", ""),
                    run.get("detection_count", 0),
                ])
            return Response(
                content=buf.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="project-{project_id}-report.csv"'},
            )

        import json
        payload = {"project_id": project_id, "summary": summary, "runs": runs, "jobs_count": len(jobs)}
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="project-{project_id}-report.json"'},
        )

    @router.post("/api/v1/projects/{project_id}/runs", status_code=202)
    def create_run(project_id: str, request: CreateRunRequest) -> dict[str, str]:
        try:
            run_id = store.create_run(project_id, request.mode, request.config, request.model_id)
            return {"run_id": run_id, "status": "queued"}
        except (ValueError, StoreError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
