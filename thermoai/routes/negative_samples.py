"""Negative-sample management endpoints."""
from typing import Any, Callable
from pathlib import Path
import re
import uuid

from ..filesystem import PathBoundaryError, reject_linked_path_components, resolve_within_root
from ..store import StoreError

try:
    from fastapi import APIRouter, HTTPException, Query, Response
except ImportError:  # pragma: no cover - headless test fallback
    APIRouter = Any  # type: ignore[misc,assignment]
    Response = Any  # type: ignore[misc,assignment]
    def Query(default: Any = None, **_kw: Any) -> Any:  # type: ignore[no-redef]
        return default
    class HTTPException(Exception):  # type: ignore[no-redef]
        def __init__(self, status_code: int, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

from ..schemas import (NegativeSampleAddRequest, NegativeSampleClipRequest,
    NegativeSampleGeoJSONImportRequest,
                       NegativeSamplePreviewRequest, ExportExcludedHardNegativesRequest)


def _constrain_negative_sample_path(
    raw_path: str,
    *,
    allowed_root: Path | None,
    app_home: Path | None = None,
    label: str = "Negative-sample path",
) -> str:
    """Confinements for negative-sample sources in hosted mode (SOLARPV_DATA_ROOT or app_home/negative_samples)."""
    if allowed_root is None:
        return str(raw_path)
    data_root = Path(allowed_root).expanduser().resolve(strict=True)
    candidate = Path(str(raw_path).strip()).expanduser()
    roots = [data_root]
    if app_home is not None:
        app_home_res = Path(app_home).expanduser().resolve()
        for extra_sub in (app_home_res / "negative_samples", app_home_res / "cache" / "ai_detection_inputs"):
            if extra_sub.is_dir() and extra_sub not in roots:
                roots.append(extra_sub)
    if not candidate.is_absolute():
        candidate = data_root / candidate
    for root in roots:
        try:
            reject_linked_path_components(root, candidate, label=label)
            return str(resolve_within_root(root, candidate, label=label, must_exist=True))
        except (PathBoundaryError, OSError, ValueError):
            continue
    raise PathBoundaryError(f"{label} is outside SOLARPV_DATA_ROOT.")


def build_router(
    *,
    negative_sample_store: Callable[[], Any],
    store: Any,
    app_home: Path,
    allowed_root: Path | None = None,
) -> APIRouter:
    """Reuse the application's configured negative-sample store factory."""
    router = APIRouter()
    boundary = Path(allowed_root).expanduser().resolve(strict=True) if allowed_root is not None else None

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
            safe_path = _constrain_negative_sample_path(
                request.path, allowed_root=boundary, app_home=app_home, label="Negative-sample preview path"
            )
            from ..negative_samples import preview_negative_source
            return preview_negative_source(safe_path)
        except PathBoundaryError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/train/negative-samples/tile")
    def get_negative_sample_tile(
        path: str = Query(..., min_length=1, max_length=4096),
        z: int = Query(..., ge=0, le=24),
        x: int = Query(..., ge=0),
        y: int = Query(..., ge=0),
    ):
        try:
            safe_path = _constrain_negative_sample_path(
                path, allowed_root=boundary, app_home=app_home, label="Negative-sample tile path"
            )
            from ..negative_samples import render_negative_raster_tile
            png_bytes = render_negative_raster_tile(safe_path, z, x, y)
            return Response(content=png_bytes, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})
        except PathBoundaryError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/negative-samples/clip")
    def clip_negative_sample(request: NegativeSampleClipRequest) -> dict[str, Any]:
        try:
            safe_source = _constrain_negative_sample_path(
                request.source_path, allowed_root=boundary, app_home=app_home, label="Negative-sample clip source"
            )
            result = negative_sample_store().clip_region(
                safe_source, request.x, request.y, request.width, request.height,
                request.category, tile_orthomosaic=request.tile_orthomosaic,
                tile_width=request.tile_width, tile_height=request.tile_height, overlap=request.overlap,
            )
            sources = negative_sample_store().list_sources()
            result["sources"] = sources
            result["image_count"] = sum(item["image_count"] for item in sources)
            return result
        except PathBoundaryError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/negative-samples")
    def add_negative_sample_source(request: NegativeSampleAddRequest) -> dict[str, Any]:
        try:
            safe_folder = _constrain_negative_sample_path(
                request.path, allowed_root=boundary, app_home=app_home, label="Negative-sample folder"
            )
            result = negative_sample_store().add_folder(safe_folder, request.category)
            return {"source": result, "sources": negative_sample_store().list_sources()}
        except PathBoundaryError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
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


    @router.post("/api/v1/train/negative-samples/import-geojson")
    def import_negative_geojson_route(request: NegativeSampleGeoJSONImportRequest) -> dict[str, Any]:
        """Import clean module polygons (1.0x 1024x1024 tiles) or false-issue polygons (2.0x hard negatives) from GeoJSON."""
        try:
            safe_src = _constrain_negative_sample_path(
                request.source_path, allowed_root=boundary, app_home=app_home, label="Negative GeoJSON raster"
            )
            safe_gj = _constrain_negative_sample_path(
                request.geojson_path, allowed_root=boundary, app_home=app_home, label="Negative GeoJSON vector"
            )
            from ..negative_samples import import_negative_samples_from_geojson
            return import_negative_samples_from_geojson(
                neg_store=negative_sample_store(),
                app_home=app_home,
                source_path=safe_src,
                geojson_path=safe_gj,
                geojson_crs=request.geojson_crs,
                category=request.category,
                as_hard_negative_2x=bool(request.as_hard_negative_2x),
                module_type=request.module_type,
                tile_clean_modules_1024=bool(request.tile_clean_modules_1024),
                padding_fraction=float(request.padding_fraction),
            )
        except PathBoundaryError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
