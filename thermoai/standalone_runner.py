"""Non-disruptive standalone inference facade & in-memory persistence adapter.

Zero ASGI/FastAPI/Starlette/`thermoai.api` imports: keeps existing live webapp, worker,
and Batch Process SQLite flows 100% untouched while enabling headless CLI/edge execution.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Any, Callable, Protocol, runtime_checkable
import uuid


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@runtime_checkable
class PersistencePort(Protocol):
    """Minimal persistence contract shared by SQLiteStore and InMemoryPersistenceAdapter."""

    def ensure_default_project(self) -> dict[str, Any]: ...
    def create_run(self, project_id: str, kind: str, config: dict[str, Any] | None = None) -> str: ...
    def create_job(self, job_id: str, project_id: str, run_id: str, kind: str, request: dict[str, Any]) -> None: ...
    def update_job(self, job_id: str, **fields: Any) -> None: ...
    def get_job(self, job_id: str) -> dict[str, Any] | None: ...
    def persist_inference_result(self, job_id: str, result: dict[str, Any], *, dispatch_owner: str | None = None) -> int: ...


class InMemoryPersistenceAdapter:
    """Thread-safe zero-SQLite persistence adapter for standalone CLI / edge batch execution."""

    def __init__(self, project_name: str = "Standalone") -> None:
        self._lock = threading.RLock()
        self._project = {"id": "standalone-default", "name": project_name, "created_at": _utc_now()}
        self._runs: dict[str, dict[str, Any]] = {}
        self._jobs: dict[str, dict[str, Any]] = {}
        self._detections_by_job: dict[str, list[dict[str, Any]]] = {}
        self._exports: list[dict[str, Any]] = []

    def ensure_default_project(self) -> dict[str, Any]:
        """Execute ensure default project on ``InMemoryPersistenceAdapter``."""
        return dict(self._project)

    def create_run(self, project_id: str, kind: str, config: dict[str, Any] | None = None) -> str:
        """Execute create run on ``InMemoryPersistenceAdapter``."""
        rid = f"run-{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._runs[rid] = {"id": rid, "project_id": project_id, "kind": kind, "config": dict(config or {}), "created_at": _utc_now()}
        return rid

    def create_job(self, job_id: str, project_id: str, run_id: str, kind: str, request: dict[str, Any]) -> None:
        """Execute create job on ``InMemoryPersistenceAdapter``."""
        with self._lock:
            self._jobs[job_id] = {
                "id": job_id,
                "project_id": project_id,
                "run_id": run_id,
                "kind": kind,
                "status": "queued",
                "phase": "queued",
                "message": "",
                "request": dict(request),
                "result": None,
                "error": None,
                "created_at": _utc_now(),
                "updated_at": _utc_now(),
            }

    def update_job(self, job_id: str, **fields: Any) -> None:
        """Execute update job on ``InMemoryPersistenceAdapter``."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, val in fields.items():
                if val is not None or key in {"error", "result"}:
                    job[key] = val
            job["updated_at"] = _utc_now()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Execute get job on ``InMemoryPersistenceAdapter``."""
        with self._lock:
            job = self._jobs.get(job_id)
            return json.loads(json.dumps(job)) if job is not None else None

    def persist_inference_result(
        self,
        job_id: str,
        result: dict[str, Any],
        *,
        dispatch_owner: str | None = None,
    ) -> int:
        """Execute persist inference result on ``InMemoryPersistenceAdapter``."""
        _ = dispatch_owner
        count = 0
        flat: list[dict[str, Any]] = []
        for asset in (result.get("assets") or []):
            if not isinstance(asset, dict):
                continue
            for det in (asset.get("detections") or []):
                if isinstance(det, dict):
                    flat.append(dict(det))
                    count += 1
        with self._lock:
            self._detections_by_job[job_id] = flat
            if job_id in self._jobs:
                self._jobs[job_id]["result"] = result
                self._jobs[job_id]["updated_at"] = _utc_now()
        return count

    def register_export(self, project_id: str, kind: str, path: str | Path, **meta: Any) -> str:
        """Execute register export on ``InMemoryPersistenceAdapter``."""
        eid = f"exp-{uuid.uuid4().hex[:10]}"
        with self._lock:
            self._exports.append({"id": eid, "project_id": project_id, "kind": kind, "path": str(path), **meta})
        return eid


def run_standalone_detection(
    *,
    assets: list[dict[str, Any]],
    store: PersistencePort | None = None,
    enable_yoloe_pass2: bool = False,
    yoloe_weights_path: str | None = None,
    yoloe_predictor_fn: Callable[..., list[dict[str, Any]]] | None = None,
    auto_vlm_review: bool = True,
    auto_vlm_gate_mode: str = "smart",
    vlm_verifier_fn: Callable[..., dict[str, Any] | None] | None = None,
    export_geojson_path: str | Path | None = None,
    module_type: str = "other",
) -> dict[str, Any]:
    """Execute standalone Pass-2 YOLOE + Gate-D VLM Review + GeoJSON export without ASGI or SQLite."""
    from .export import build_inference_geojson
    from .inference_job_runner import run_automated_vlm_review_on_assets
    from .yoloe_pass2 import YOLOEPass2Config, YOLOEPass2Connector

    persistence = store if store is not None else InMemoryPersistenceAdapter()
    proj = persistence.ensure_default_project()
    has_georef = any(isinstance(a, dict) and a.get("coordinate_space") == "georeferenced" for a in (assets or []))
    run_mode = "ortho_only" if (has_georef or not assets) else "images_only_batch"
    run_id = persistence.create_run(proj["id"], run_mode, {"standalone": True, "module_type": module_type})
    job_id = f"standalone-{uuid.uuid4().hex[:12]}"
    persistence.create_job(job_id, proj["id"], run_id, "inference", {"standalone": True})
    persistence.update_job(job_id, status="running", phase="postprocess", message="Running standalone pipeline")

    working_assets = json.loads(json.dumps(assets))
    yoloe_summaries: list[dict[str, Any]] = []
    if enable_yoloe_pass2:
        conn = YOLOEPass2Connector(
            YOLOEPass2Config(enabled=True, weights_path=yoloe_weights_path, module_type=module_type),
            predictor_fn=yoloe_predictor_fn,
        )
        for asset in working_assets:
            if not isinstance(asset, dict):
                continue
            y_res = conn.run_on_orthomosaic(
                pass1_detections=list(asset.get("detections") or []),
                image_rgb=None,
                asset_path=asset.get("asset_path") or asset.get("path"),
                width=asset.get("width"),
                height=asset.get("height"),
            )
            if y_res.recoveries:
                asset.setdefault("detections", []).extend(y_res.recoveries)
            yoloe_summaries.append({
                "asset_id": asset.get("asset_id"),
                "skipped": y_res.skipped,
                "skip_reason": y_res.skip_reason,
                "recovered_count": len(y_res.recoveries),
                "gate_c_rejected": y_res.gate_c_rejected,
                "prompts_retained_count": y_res.prompts_retained_count,
                "prompts_dropped_count": y_res.prompts_dropped_count,
            })

    vlm_summary = run_automated_vlm_review_on_assets(
        working_assets,
        auto_vlm_review=auto_vlm_review,
        gate_mode=auto_vlm_gate_mode,
        module_type=module_type,
        vlm_verifier_fn=vlm_verifier_fn,
    )

    geojson_doc: dict[str, Any] | None = None
    georef_assets = [a for a in working_assets if isinstance(a, dict) and a.get("coordinate_space") == "georeferenced"]
    if georef_assets:
        geojson_doc = build_inference_geojson(georef_assets)
        if export_geojson_path is not None:
            out_p = Path(export_geojson_path).expanduser()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(geojson_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    result_payload = {
        "job_id": job_id,
        "run_id": run_id,
        "assets": working_assets,
        "yoloe_pass2_summary": yoloe_summaries,
        "vlm_review_summary": vlm_summary,
        "geojson_feature_count": len(geojson_doc["features"]) if geojson_doc is not None else 0,
    }
    persisted = persistence.persist_inference_result(job_id, result_payload) if working_assets else 0
    result_payload["persisted_detection_count"] = persisted
    persistence.update_job(job_id, status="completed", phase="completed", result=result_payload)
    return {**result_payload, "geojson": geojson_doc}
