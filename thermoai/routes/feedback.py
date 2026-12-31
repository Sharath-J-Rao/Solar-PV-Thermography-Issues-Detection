"""HTTP endpoints for inspecting, previewing, deleting, and clearing harvested training feedback from the UI."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from ..feedback_manager import (
    clear_all_reviewed_data,
    clear_harvested_feedback,
    delete_feedback_by_class,
    delete_single_feedback_item,
    list_harvested_feedback,
    resolve_feedback_item_image,
)


def build_feedback_router(*, store: Any, app_home: Path) -> APIRouter:
    """Execute build feedback router."""
    router = APIRouter(tags=["reviewed_feedback"])

    def _pid(project_id: str | None) -> str:
        if project_id and str(project_id).strip():
            return str(project_id).strip()
        return str((store.ensure_default_project() or {}).get("id") or "default")

    @router.get("/api/v1/train/feedback")
    def get_harvested_feedback(
        project_id: str | None = Query(default=None, max_length=128),
        bucket: str | None = Query(default=None, max_length=40),
        limit: int = Query(default=300, ge=1, le=1000),
    ) -> dict[str, Any]:
        try:
            return list_harvested_feedback(app_home=app_home, project_id=_pid(project_id), bucket=bucket, limit=limit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/train/feedback/crop", response_model=None)
    def get_harvested_feedback_crop(
        bucket: str = Query(..., max_length=40),
        item_id: str = Query(..., max_length=260),
        project_id: str | None = Query(default=None, max_length=128),
    ) -> Any:
        try:
            img_path = resolve_feedback_item_image(app_home=app_home, project_id=_pid(project_id), bucket=bucket, item_id=item_id)
            return FileResponse(img_path, media_type="image/png", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.delete("/api/v1/train/feedback/item")
    def delete_harvested_feedback_item(
        bucket: str = Query(..., max_length=40),
        item_id: str = Query(..., max_length=260),
        project_id: str | None = Query(default=None, max_length=128),
    ) -> dict[str, Any]:
        pid = _pid(project_id)
        try:
            deleted = delete_single_feedback_item(app_home=app_home, project_id=pid, bucket=bucket, item_id=item_id)
            summary = list_harvested_feedback(app_home=app_home, project_id=pid, limit=300)
            return {"deleted": deleted, "counts": summary["counts"]}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/feedback/delete-class")
    def delete_harvested_feedback_by_class_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = payload if isinstance(payload, dict) else {}
        pid = _pid(body.get("project_id"))
        cls_name = str(body.get("class_name") or "").strip()
        if not cls_name:
            raise HTTPException(status_code=422, detail="class_name is required.")
        try:
            return delete_feedback_by_class(
                app_home=app_home,
                project_id=pid,
                class_name=cls_name,
                bucket=body.get("bucket"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def _ensure_feedback_idle() -> None:
        # Avoid deleting crops while training or batch inference is using them.
        active = getattr(store, "get_latest_active_job_status", None)
        if callable(active) and (active("training") or active("inference")):
            raise HTTPException(status_code=409, detail="Wait for active or queued training/inference jobs before clearing feedback.")

    @router.post("/api/v1/train/feedback/clear")
    def clear_harvested_feedback_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        _ensure_feedback_idle()
        body = payload or {}
        pid = _pid(body.get("project_id"))
        _pool_aliases = {
            "all": "all",
            "missed_2x": "missed_2x",
            "missed_issues": "missed_2x",
            "missed": "missed_2x",
            "confirmed_tp_1x": "confirmed_tp_1x",
            "confirmed_positives": "confirmed_tp_1x",
            "confirmed_tp": "confirmed_tp_1x",
            "hard_negative_2x": "hard_negative_2x",
            "hard_negatives": "hard_negative_2x",
            "hard_neg": "hard_negative_2x",
        }
        try:
            raw_pools = body.get("pools")
            if isinstance(raw_pools, list) and raw_pools and not body.get("target"):
                # Validate the entire request before changing anything; deduplicate work.
                targets = []
                for rp in raw_pools:
                    canon_t = _pool_aliases.get(str(rp or "").strip().casefold())
                    if not canon_t:
                        raise ValueError(f"Unsupported feedback pool: {rp!r}")
                    if canon_t not in targets:
                        targets.append(canon_t)
                if "all" in targets or set(targets) == {"missed_2x", "confirmed_tp_1x", "hard_negative_2x"}:
                    targets = ["all"]
                results = [clear_harvested_feedback(app_home=app_home, project_id=pid, target=t) for t in targets]
                return {"ok": True, "cleared": results, "counts": results[-1]["counts"]}
            raw_t = str(body.get("target") or "all").strip().casefold()
            canon_target = _pool_aliases.get(raw_t, raw_t)
            return clear_harvested_feedback(app_home=app_home, project_id=pid, target=canon_target)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/feedback/purge-all")
    def purge_all_reviewed_feedback_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = payload if isinstance(payload, dict) else {}
        pid = _pid(body.get("project_id"))
        dry_run = bool(body.get("dry_run", False))
        if not dry_run:
            _ensure_feedback_idle()
        try:
            return clear_all_reviewed_data(app_home=app_home, project_id=pid, dry_run=dry_run)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
