"""Negative-sample management endpoints."""
from typing import Any, Callable
from pathlib import Path
import re
import uuid

from ..filesystem import reject_linked_path_components
from ..store import StoreError

from fastapi import APIRouter, HTTPException, Query, Response

from ..schemas import (NegativeSampleAddRequest, NegativeSampleClipRequest,
                       NegativeSamplePreviewRequest, ExportExcludedHardNegativesRequest)


def build_router(*, negative_sample_store: Callable[[], Any], store: Any, app_home: Path) -> APIRouter:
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

    @router.get("/api/v1/train/negative-samples/tile")
    def get_negative_sample_tile(
        path: str = Query(..., min_length=1, max_length=4096),
        z: int = Query(..., ge=0, le=24),
        x: int = Query(..., ge=0),
        y: int = Query(..., ge=0),
    ):
        from fastapi import Response
        try:
            from ..negative_samples import render_negative_raster_tile
            png_bytes = render_negative_raster_tile(path, z, x, y)
            return Response(content=png_bytes, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})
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

    @router.post("/api/v1/train/negative-samples/export-excluded")
    def export_excluded_hard_negatives(request: ExportExcludedHardNegativesRequest) -> dict[str, Any]:
        """Create technology-separated crops from explicitly reviewer-excluded detections."""
        try:
            from ..negative_samples import export_excluded_detection_crops
            from ..module_types import module_type_folder_name
            selected_ids = list(dict.fromkeys(str(value).strip() for value in request.detection_ids if str(value).strip()))
            if len(selected_ids) != len(request.detection_ids):
                raise ValueError("Detection IDs must be non-empty and unique")
            detections = store.list_detections_by_ids(request.run_id, selected_ids)
            by_id = {str(item.get("id")): item for item in detections}
            missing = [value for value in selected_ids if value not in by_id]
            if missing:
                raise HTTPException(status_code=404, detail=f"Unknown detection IDs in this run: {', '.join(missing[:10])}")
            records = [by_id[value] for value in selected_ids]
            not_excluded = [str(item.get("id")) for item in records if not item.get("excluded")]
            if not_excluded:
                raise HTTPException(status_code=409, detail="Only detections explicitly excluded by a reviewer can be exported as hard negatives")
            technology_folder = module_type_folder_name(request.module_type)
            output_root = reject_linked_path_components(
                app_home, app_home / "negative_samples" / "hard_negatives" / technology_folder,
                label="Hard-negative output folder",
            )
            output_root.mkdir(parents=True, exist_ok=True)
            safe_run = re.sub(r"[^A-Za-z0-9_-]+", "_", request.run_id)[:64] or "run"
            output_dir = reject_linked_path_components(
                app_home, output_root / f"{safe_run}_{uuid.uuid4().hex[:8]}", label="Hard-negative batch folder"
            )
            result = export_excluded_detection_crops(
                records, output_dir, run_id=request.run_id, module_type=request.module_type
            )
            result["training_data_path"] = f"Training Data/Datasets/{technology_folder}"
            result["note"] = "Export is kept separate by PV technology and is not automatically added to another technology's training dataset."
            return result
        except HTTPException:
            raise
        except (StoreError, ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
