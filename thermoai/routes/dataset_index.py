"""Bounded dataset directory-index API."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..dataset_index import DatasetIndexError, DatasetIndexService


class DatasetIndexScanRequest(BaseModel):
    """Validated request/response schema for dataset index scan request."""
    root: str = Field(min_length=1, max_length=4096)


def build_router(*, store: Any, allowed_root: str | Path | None = None) -> APIRouter:
    """Execute build router."""
    router = APIRouter(prefix="/api/v1/dataset-index", tags=["dataset-index"])
    service = DatasetIndexService(store, allowed_root=allowed_root)

    @router.post("/scan")
    def scan_directory(request: DatasetIndexScanRequest) -> dict[str, Any]:
        """Recursively index file metadata beneath the explicitly supplied root."""
        try:
            return service.scan(request.root)
        except DatasetIndexError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=422, detail=f"Could not scan dataset root: {exc}") from exc

    @router.get("/scans/{scan_id}")
    def get_scan(scan_id: str) -> dict[str, Any]:
        result = service.get_scan(scan_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Dataset index scan was not found.")
        return result

    @router.get("/status")
    def get_root_status(root: str = Query(..., min_length=1, max_length=4096)) -> dict[str, Any]:
        """Return the latest scan state, including a currently running scan ID."""
        try:
            result = service.get_root_status(root)
        except DatasetIndexError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=422, detail=f"Could not resolve dataset root: {exc}") from exc
        if result is None:
            raise HTTPException(status_code=404, detail="Dataset root has not been indexed.")
        return result

    @router.get("/files")
    def list_indexed_files(
        root: str = Query(..., min_length=1, max_length=4096),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=200),
        include_missing: bool = False,
    ) -> dict[str, Any]:
        try:
            return service.list_files(root, offset=offset, limit=limit, include_missing=include_missing)
        except DatasetIndexError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=422, detail=f"Could not resolve dataset root: {exc}") from exc

    return router
