"""Project and run registry routes with explicit store injection."""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Literal

from ..auth import tenant_allows_project
from ..export import _safe_csv_cell
from ..schemas import CreateProjectRequest, CreateRunRequest
from ..store import StoreError

try:
    from fastapi import APIRouter, HTTPException, Query, Request
    from fastapi.responses import Response
except ImportError:  # pragma: no cover - headless test fallback
    APIRouter = Any  # type: ignore[misc,assignment]
    Request = Any  # type: ignore[misc,assignment]
    Response = Any  # type: ignore[misc,assignment]
    def Query(default: Any = None, **_kw: Any) -> Any:  # type: ignore[no-redef]
        return default
    class HTTPException(Exception):  # type: ignore[no-redef]
        def __init__(self, status_code: int, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail




def build_router(store: Any) -> APIRouter:
    """Execute build router."""
    router = APIRouter(tags=["projects"])

    @router.get("/api/v1/projects")
    def list_projects(http_request: Request) -> list[dict[str, Any]]:
        principal = getattr(getattr(http_request, "state", None), "principal", None)
        projects = [p for p in store.list_projects() if tenant_allows_project(principal, p)]
        enriched: list[dict[str, Any]] = []
        for proj in projects:
            item = dict(proj)
            try:
                jobs = store.list_project_records(str(proj["id"]), "jobs")
                done_inf = [
                    j for j in jobs
                    if isinstance(j, dict) and j.get("kind") == "inference" and j.get("status") == "completed"
                ]
                if done_inf:
                    done_inf.sort(key=lambda j: str(j.get("updated_at") or j.get("created_at") or ""), reverse=True)
                    item["latest_inference_job_id"] = str(done_inf[0].get("id") or done_inf[0].get("job_id") or "") or None
            except Exception:
                item["latest_inference_job_id"] = None
            enriched.append(item)
        return enriched

    @router.post("/api/v1/projects", status_code=201)
    def create_project(request: CreateProjectRequest, http_request: Request) -> dict[str, Any]:
        try:
            principal = getattr(getattr(http_request, "state", None), "principal", None)
            p_tenant = str(getattr(principal, "tenant_id", "") or "").strip()
            proj_settings = dict(request.settings or {})
            if p_tenant and p_tenant != "default":
                proj_settings["tenant_id"] = p_tenant
            return store.create_project(request.name, proj_settings)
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
            counts_map = summary.get("counts") if isinstance(summary, dict) else None
            jobs_total = (
                int(counts_map["jobs"])
                if isinstance(counts_map, dict) and "jobs" in counts_map
                else len(store.list_jobs(project_id, limit=1000) if hasattr(store, "list_jobs") else store.list_project_records(project_id, "jobs"))
            )
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        safe_pid = re.sub(r"[^A-Za-z0-9._-]+", "_", str(project_id)).strip("._")[:80] or "project"
        if format == "csv":
            buf = io.StringIO(newline="")
            writer = csv.writer(buf)
            writer.writerow(["run_id", "mode", "status", "created_at", "detection_count"])
            for run in runs:
                writer.writerow([
                    _safe_csv_cell(run.get("id", "")),
                    _safe_csv_cell(run.get("mode", "")),
                    _safe_csv_cell(run.get("status", "")),
                    _safe_csv_cell(run.get("created_at", "")),
                    int(run.get("detection_count", 0) or 0),
                ])
            return Response(
                content=buf.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="project-{safe_pid}-report.csv"'},
            )

        import json
        payload = {"project_id": project_id, "summary": summary, "runs": runs, "jobs_count": jobs_total}
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="project-{safe_pid}-report.json"'},
        )

    @router.post("/api/v1/projects/{project_id}/runs", status_code=202)
    def create_run(project_id: str, request: CreateRunRequest) -> dict[str, str]:
        try:
            run_id = store.create_run(project_id, request.mode, request.config, request.model_id)
            return {"run_id": run_id, "status": "queued"}
        except (ValueError, StoreError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
