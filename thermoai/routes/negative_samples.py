"""Negative-sample management endpoints."""
from typing import Any, Callable

from fastapi import APIRouter, HTTPException

from ..schemas import NegativeSampleAddRequest, NegativeSampleClipRequest, NegativeSamplePreviewRequest


def build_router(*, negative_sample_store: Callable[[], Any]) -> APIRouter:
    """Reuse the application's configured negative-sample store factory."""
    router = APIRouter()

    @router.get("/api/v1/train/negative-samples")
    def list_negative_sample_sources() -> dict[str, Any]:
        try:
            sources = negative_sample_store().list_sources()
            return {"sources": sources, "image_count": sum(item["image_count"] for item in sources)}
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/api/v1/train/negative-samples/preview")
    def preview_negative_sample(request: NegativeSamplePreviewRequest) -> dict[str, Any]:
        try:
            from ..negative_samples import preview_negative_source
            return preview_negative_source(request.path)
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/negative-samples/clip")
    def clip_negative_sample(request: NegativeSampleClipRequest) -> dict[str, Any]:
        try:
            result = negative_sample_store().clip_region(
                request.source_path, request.x, request.y, request.width, request.height,
                request.category, tile_orthomosaic=request.tile_orthomosaic,
                tile_width=request.tile_width, tile_height=request.tile_height, overlap=request.overlap,
            )
            sources = negative_sample_store().list_sources()
            result["sources"] = sources
            result["image_count"] = sum(item["image_count"] for item in sources)
            return result
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/negative-samples")
    def add_negative_sample_source(request: NegativeSampleAddRequest) -> dict[str, Any]:
        try:
            result = negative_sample_store().add_folder(request.path, request.category)
            return {"source": result, "sources": negative_sample_store().list_sources()}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.delete("/api/v1/train/negative-samples/{source_id}")
    def remove_negative_sample_source(source_id: str) -> dict[str, Any]:
        try:
            removed = negative_sample_store().remove(source_id)
            if not removed:
                raise HTTPException(status_code=404, detail="Negative-sample folder was not found")
            sources = negative_sample_store().list_sources()
            return {"removed": True, "sources": sources,
                    "image_count": sum(item["image_count"] for item in sources)}
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return router
