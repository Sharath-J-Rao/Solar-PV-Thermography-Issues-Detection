"""Sequential training scheduler & Autonomous Copilot Supervisor controller and router.

Encapsulates scheduler & Copilot validation, hosted path-jail checks, and error
mapping in `CopilotSupervisorController` so `thermoai/api.py` keeps thin 1-line
delegating `@app.*` endpoints (preserving frozen static test contracts) while
standalone callers can still mount `build_router()`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from ..filesystem import PathBoundaryError, reject_linked_path_components, resolve_within_root


class CopilotSupervisorController:
    """Shared controller for sequential training scheduler & Autonomous Copilot HTTP endpoints."""

    def __init__(
        self,
        training_scheduler_service: Any,
        *,
        hosted_data_root: Path | None = None,
    ) -> None:
        self._svc = training_scheduler_service
        self._hosted_root = hosted_data_root

    def get_status(self) -> dict[str, Any]:
        """Execute get status on ``CopilotSupervisorController``."""
        return self._svc.get_status()

    def save_lists(self, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Execute save lists on ``CopilotSupervisorController``."""
        raw_lists = payload.get("lists") if isinstance(payload, dict) else None
        if not isinstance(raw_lists, list):
            raise HTTPException(status_code=422, detail="Provide a 'lists' array of sequential run lists.")
        return self._svc.save_lists(raw_lists)

    def start(self, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Execute start on ``CopilotSupervisorController``."""
        req_doc = dict(payload) if isinstance(payload, dict) else {}
        if self._hosted_root is not None:
            try:
                for pfield in ("dataset_parent", "validation_dataset_dir"):
                    raw_v = str(req_doc.get(pfield) or "").strip()
                    if raw_v:
                        raw_p = Path(raw_v).expanduser()
                        reject_linked_path_components(self._hosted_root, raw_p, label=pfield)
                        req_doc[pfield] = str(resolve_within_root(self._hosted_root, raw_p, label=pfield, must_exist=True))
            except (PathBoundaryError, OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=403, detail="Scheduled training dataset path is outside the hosted data root.") from exc
        try:
            return self._svc.start(req_doc)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def stop(self, payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        """Execute stop on ``CopilotSupervisorController``."""
        cancel_active = bool((payload or {}).get("cancel_active_job", False))
        return self._svc.stop(cancel_active_job=cancel_active)

    def resume_interrupted(self, payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        """Execute resume interrupted on ``CopilotSupervisorController``."""
        reattach = bool((payload or {}).get("reattach_copilot", True))
        try:
            return self._svc.resume_interrupted(reattach_copilot=reattach)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def skip(self) -> dict[str, Any]:
        """Execute skip on ``CopilotSupervisorController``."""
        return self._svc.skip_current()

    def add_run(self, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Execute add run on ``CopilotSupervisorController``."""
        doc = dict(payload) if isinstance(payload, dict) else {}
        item_doc = dict(doc["item"]) if isinstance(doc.get("item"), dict) else {
            k: v for k, v in doc.items() if k not in {"list_id", "append_to_active", "save_to_list"}
        }
        if self._hosted_root is not None and item_doc.get("base_model_override"):
            try:
                raw_bm = Path(str(item_doc["base_model_override"])).expanduser()
                reject_linked_path_components(self._hosted_root, raw_bm, label="base_model_override")
                item_doc["base_model_override"] = str(
                    resolve_within_root(self._hosted_root, raw_bm, label="base_model_override", must_exist=True)
                )
            except (PathBoundaryError, OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=403, detail="Scheduled run checkpoint path is outside the hosted data root.") from exc
        try:
            return self._svc.add_run(
                item_doc,
                list_id=str(doc.get("list_id") or "").strip() or None,
                append_to_active=bool(doc.get("append_to_active", True)),
                save_to_list=bool(doc.get("save_to_list", True)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def copilot_status(self) -> dict[str, Any]:
        """Execute copilot status on ``CopilotSupervisorController``."""
        return self._svc.copilot_supervisor.get_snapshot()

    def copilot_intervene(self, payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        """Execute copilot intervene on ``CopilotSupervisorController``."""
        reason = str((payload or {}).get("reason") or "Operator requested manual control.")
        return self._svc.intervene_copilot(reason=reason)

    def copilot_resume(self) -> dict[str, Any]:
        """Execute copilot resume on ``CopilotSupervisorController``."""
        return self._svc.resume_copilot()


def build_router(
    training_scheduler_service: Any,
    *,
    hosted_data_root: Path | None = None,
) -> APIRouter:
    """Build a standalone APIRouter backed by `CopilotSupervisorController`."""
    ctrl = CopilotSupervisorController(
        training_scheduler_service,
        hosted_data_root=hosted_data_root,
    )
    router = APIRouter(tags=["training-scheduler", "copilot"])
    router.add_api_route("/api/v1/train/scheduler/status", ctrl.get_status, methods=["GET"])
    router.add_api_route("/api/v1/train/scheduler/lists", ctrl.save_lists, methods=["POST"])
    router.add_api_route("/api/v1/train/scheduler/start", ctrl.start, methods=["POST"], status_code=202)
    router.add_api_route("/api/v1/train/scheduler/stop", ctrl.stop, methods=["POST"])
    router.add_api_route("/api/v1/train/scheduler/resume-interrupted", ctrl.resume_interrupted, methods=["POST"], status_code=202)
    router.add_api_route("/api/v1/train/scheduler/skip", ctrl.skip, methods=["POST"])
    router.add_api_route("/api/v1/train/scheduler/add-run", ctrl.add_run, methods=["POST"])
    router.add_api_route("/api/v1/train/scheduler/copilot/status", ctrl.copilot_status, methods=["GET"])
    router.add_api_route("/api/v1/train/scheduler/copilot/intervene", ctrl.copilot_intervene, methods=["POST"])
    router.add_api_route("/api/v1/train/scheduler/copilot/resume", ctrl.copilot_resume, methods=["POST"])
    return router
