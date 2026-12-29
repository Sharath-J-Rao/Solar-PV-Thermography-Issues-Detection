"""Unified test-runner HTTP controller & router (`/api/v1/tests/*` + `/api/v1/system/test-runner/*`).

Encapsulates hosted-mode security enforcement and response/error mapping in
`TestRunnerController` so `thermoai/api.py` keeps thin 1-line delegating `@app.*`
endpoints (preserving frozen static test contracts) while standalone callers can
still mount `build_router()`.
"""
from __future__ import annotations

import os
from typing import Any, Callable

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response


class TestRunnerController:
    """Shared controller enforcing hosted-mode security and error mapping for test-runner routes."""

    def __init__(
        self,
        test_runner_service: Any,
        *,
        deploy_mode: str = "desktop",
        allow_hosted_runner_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._svc = test_runner_service
        self._deploy_mode = deploy_mode
        self._allow_hosted_fn = allow_hosted_runner_fn

    def _require_hosted_runner_enabled(self) -> None:
        allowed = (
            bool(self._allow_hosted_fn())
            if callable(self._allow_hosted_fn)
            else os.environ.get("SOLARPV_ALLOW_HOSTED_TEST_RUNNER", "").strip() == "1"
        )
        if self._deploy_mode == "hosted" and not allowed:
            raise HTTPException(
                status_code=403,
                detail="Test Runner subprocess execution is disabled in hosted mode unless SOLARPV_ALLOW_HOSTED_TEST_RUNNER=1.",
            )

    def _start_suite(
        self,
        suite_id: str,
        *,
        filter_expr: str | None = None,
        live_orchestrator: bool = False,
    ) -> dict[str, Any]:
        self._require_hosted_runner_enabled()
        try:
            if live_orchestrator:
                return self._svc.start(
                    suite_id,
                    filter_expr=filter_expr,
                    live_orchestrator=True,
                )
            return self._svc.start(suite_id, filter_expr=filter_expr)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def get_status(self) -> dict[str, Any]:
        """Return live status, counts, output, and suites for the unified test runner."""
        return self._svc.get_status()

    def run_all(self, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        """One-click unattended execution of the full pytest suite + orchestrator verification."""
        doc = payload if isinstance(payload, dict) else {}
        filter_expr = doc.get("filter_expr")
        return self._start_suite(
            "run_all",
            filter_expr=str(filter_expr) if filter_expr else None,
            live_orchestrator=bool(doc.get("live_orchestrator", False)),
        )

    def rerun_failed(self, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        """Re-run only tests that failed in the previous pytest run (`pytest --lf`)."""
        doc = payload if isinstance(payload, dict) else {}
        filter_expr = doc.get("filter_expr")
        return self._start_suite("failed_only", filter_expr=str(filter_expr) if filter_expr else None)

    def stop(self) -> dict[str, Any]:
        """Stop the active test runner subprocess tree immediately."""
        return self._svc.stop()

    def report_bundle(self) -> Response:
        """Download a single timestamped ZIP bundle containing JSON + CSV + LOG test results."""
        bundle_name, zip_bytes = self._svc.build_report_bundle_zip()
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{bundle_name}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def start_legacy(self, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Launch a selected target-host test suite asynchronously with live log streaming."""
        doc = payload if isinstance(payload, dict) else {}
        suite_id = str(doc.get("suite_id") or "full_pytest").strip()
        filter_expr = doc.get("filter_expr")
        return self._start_suite(suite_id, filter_expr=str(filter_expr) if filter_expr else None)

    def clear(self) -> dict[str, Any]:
        """Clear prior test output when idle."""
        try:
            return self._svc.clear()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


def build_router(
    test_runner_service: Any,
    *,
    deploy_mode: str = "desktop",
    allow_hosted_runner_fn: Callable[[], bool] | None = None,
) -> APIRouter:
    """Build a standalone APIRouter backed by `TestRunnerController`."""
    ctrl = TestRunnerController(
        test_runner_service,
        deploy_mode=deploy_mode,
        allow_hosted_runner_fn=allow_hosted_runner_fn,
    )
    router = APIRouter(tags=["test-runner"])
    router.add_api_route("/api/v1/tests/status", ctrl.get_status, methods=["GET"])
    router.add_api_route("/api/v1/tests/run-all", ctrl.run_all, methods=["POST"], status_code=202)
    router.add_api_route("/api/v1/tests/rerun-failed", ctrl.rerun_failed, methods=["POST"], status_code=202)
    router.add_api_route("/api/v1/tests/stop", ctrl.stop, methods=["POST"])
    router.add_api_route("/api/v1/tests/report-bundle", ctrl.report_bundle, methods=["GET"], response_model=None)
    router.add_api_route("/api/v1/system/test-runner/status", ctrl.get_status, methods=["GET"])
    router.add_api_route("/api/v1/system/test-runner/start", ctrl.start_legacy, methods=["POST"], status_code=202)
    router.add_api_route("/api/v1/system/test-runner/stop", ctrl.stop, methods=["POST"])
    router.add_api_route("/api/v1/system/test-runner/clear", ctrl.clear, methods=["POST"])
    return router
