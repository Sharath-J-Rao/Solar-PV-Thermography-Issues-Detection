"""Database-backed detection listing, pagination and summary routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query


def build_router(store: Any) -> APIRouter:
    """Build review routes around the shared SQLite store without API-module closures."""
    router = APIRouter()

    @router.get("/api/v1/runs/{run_id}/detections")
    def list_run_detections(
        run_id: str,
        limit: int = Query(default=50000, ge=1, le=50000),
        include_retired: bool = Query(default=False),
        include_excluded: bool = Query(default=False),
    ) -> list[dict[str, Any]]:
        try:
            return store.list_detections(
                run_id, limit=limit, include_retired=include_retired,
                include_excluded=include_excluded,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not retrieve run detections: {exc}") from exc

    @router.get("/api/v1/runs/{run_id}/detections/summary")
    def get_run_detection_summary(
        run_id: str, asset_path: str | None = Query(default=None, max_length=4096),
    ) -> dict[str, Any]:
        try:
            if store.get_run(run_id) is None:
                raise HTTPException(status_code=404, detail="Run not found.")
            return store.get_detection_summary(run_id, asset_path=asset_path)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not retrieve detection summary: {exc}") from exc

    @router.get("/api/v1/runs/{run_id}/detections/page")
    def list_run_detections_page(
        run_id: str,
        limit: int = Query(default=500, ge=1, le=2000),
        cursor: str | None = Query(default=None, max_length=4096),
        include_retired: bool = Query(default=False),
        include_excluded: bool = Query(default=False),
        asset_path: str | None = Query(default=None, max_length=4096),
        model_index: int | None = Query(default=None, ge=0, le=40),
        review_status: str | None = Query(default=None, max_length=32),
        min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
        search: str | None = Query(default=None, max_length=128),
    ) -> dict[str, Any]:
        try:
            if store.get_run(run_id) is None:
                raise HTTPException(status_code=404, detail="Run not found.")
            page = store.list_detections_page(
                run_id, limit=limit, cursor=cursor,
                include_retired=include_retired, include_excluded=include_excluded,
                asset_path=asset_path, model_index=model_index, review_status=review_status,
            )
            items = list(page.get("items") or [])
            if min_confidence is not None:
                items = [
                    item for item in items
                    if item.get("confidence") is None or float(item.get("confidence") or 0.0) >= min_confidence
                ]
            if search and search.strip():
                needle = search.strip().casefold()
                items = [
                    item for item in items
                    if (
                        needle in str(item.get("id") or "").casefold()
                        or needle in str(item.get("class_id") or "").casefold()
                        or needle in str(item.get("class_name") or "").casefold()
                        or needle in str(item.get("display_name") or "").casefold()
                        or needle in str(item.get("module_id") or "").casefold()
                        or needle in str(item.get("notes") or "").casefold()
                    )
                ]
            if min_confidence is not None or (search and search.strip()):
                page["items"] = items
                page["filtered_count"] = len(items)
            return page
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not retrieve run detection page: {exc}") from exc

    return router
