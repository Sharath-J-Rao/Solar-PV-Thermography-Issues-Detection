"""Small operations router for liveness, readiness and request metrics."""
from __future__ import annotations

from contextlib import closing

from typing import Any

from fastapi import APIRouter, HTTPException, Response


def build_router(*, state: Any, store: Any, version: str, deploy_mode: str,
                 schema_version: str, recovered_jobs: int) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["operations"])

    @router.get("/metrics", response_class=Response)
    def prometheus_metrics() -> Response:
        """Expose low-cardinality HTTP metrics in Prometheus text format."""
        with state.http_metrics_lock:
            total = int(state.http_requests_total)
            duration_sum = float(state.http_duration_seconds_sum)
            duration_count = int(state.http_duration_seconds_count)
            statuses = dict(state.http_responses_by_status)
        lines = [
            "# HELP solarpv_http_requests_total Total HTTP requests served.",
            "# TYPE solarpv_http_requests_total counter",
            f"solarpv_http_requests_total {total}",
            "# HELP solarpv_http_request_duration_seconds_sum Cumulative HTTP request duration.",
            "# TYPE solarpv_http_request_duration_seconds_sum counter",
            f"solarpv_http_request_duration_seconds_sum {duration_sum:.9f}",
            "# HELP solarpv_http_request_duration_seconds_count Number of timed HTTP requests.",
            "# TYPE solarpv_http_request_duration_seconds_count counter",
            f"solarpv_http_request_duration_seconds_count {duration_count}",
            "# HELP solarpv_http_responses_total HTTP responses grouped by status code.",
            "# TYPE solarpv_http_responses_total counter",
        ]
        for status, count in sorted(statuses.items()):
            lines.append(f'solarpv_http_responses_total{{status="{status}"}} {int(count)}')
        return Response(content="\n".join(lines) + "\n",
                        media_type="text/plain; version=0.0.4; charset=utf-8")

    @router.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "version": version, "mode": deploy_mode}

    @router.get("/readyz")
    def readyz() -> dict[str, Any]:
        try:
            with closing(store.connect()) as connection:
                connection.execute("SELECT 1").fetchone()
            try:
                import onnxruntime as ort
                providers = list(ort.get_available_providers())
                onnx_status = "available" if providers else "no_execution_providers"
            except ImportError:
                providers = []
                onnx_status = "not_installed_optional"
            return {"status": "ready", "database": "ok", "onnxruntime": onnx_status,
                    "onnx_providers": providers, "version": version}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Application is not ready: {exc}") from exc

    @router.get("/queue/accelerator")
    def get_accelerator_queue(limit: int = 100) -> dict[str, Any]:
        """Return bounded GPU queue positions without request payloads or paths."""
        if not 1 <= limit <= 250:
            raise HTTPException(status_code=422, detail="Queue limit must be between 1 and 250.")
        return store.get_accelerator_queue(limit=limit)

    @router.get("/health")
    def health() -> dict[str, Any]:
        from ..config import load_class_map
        return {"status": "ok", "profile": load_class_map().profile, "class_count": 41,
                "storage": "sqlite", "schema_version": schema_version,
                "recovered_interrupted_jobs": recovered_jobs}

    return router
