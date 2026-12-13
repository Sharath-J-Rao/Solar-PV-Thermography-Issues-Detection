"""Training dataset construction endpoints."""
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from ..schemas import MakeDatasetRequest, MakeDatasetFolderRequest


def build_router() -> APIRouter:
    """Register dataset construction using existing builders."""
    router = APIRouter()

    @router.post("/api/v1/dataset/make")
    def make_dataset(request: MakeDatasetRequest) -> dict[str, Any]:
        from ..dataset_builder import build_dataset_from_geojson

        try:
            from ..module_types import module_type_folder_name
            technology_folder = module_type_folder_name(request.module_type)
            technology_output = Path(request.out_dir).expanduser() / technology_folder
            return build_dataset_from_geojson(
                request.tif_path,
                request.geojson_path,
                technology_output,
                tile_width=request.tile_width,
                tile_height=request.tile_height,
                overlap=request.overlap,
                min_area_px=request.min_area_px,
                geojson_crs=request.geojson_crs,
                include_background_tiles=request.include_background_tiles,
                map_selected_classes_to_hotspot=request.map_selected_classes_to_hotspot,
                module_type=request.module_type,
                grayscale_mirror_parent=(Path(request.out_dir).expanduser() / "gray scale" / technology_folder
                                         if request.create_grayscale_mirror else None),
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/dataset/make-folder")
    def make_dataset_from_folder(request: MakeDatasetFolderRequest) -> dict[str, Any]:
        """Build one independently validated training dataset per paired subfolder."""
        from ..dataset_builder import build_datasets_from_folder

        try:
            return build_datasets_from_folder(
                request.source_root, request.out_dir,
                tile_width=request.tile_width, tile_height=request.tile_height,
                overlap=request.overlap, min_area_px=request.min_area_px,
                geojson_crs=request.geojson_crs,
                map_selected_classes_to_hotspot=request.map_selected_classes_to_hotspot,
                module_type=request.module_type,
                create_grayscale_mirror=request.create_grayscale_mirror,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
