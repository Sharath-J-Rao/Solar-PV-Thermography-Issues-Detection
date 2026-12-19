import shutil
"""Training dataset construction endpoints."""
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from ..schemas import MakeDatasetRequest, MakeDatasetFolderRequest
from ..dataset_jobs import DatasetJobBusy, DatasetJobService
from ..filesystem import PathBoundaryError


def build_router(service: DatasetJobService | None = None) -> APIRouter:
    """Register synchronous desktop endpoints and optional persisted Make Data jobs."""
    router = APIRouter()

    @router.post("/api/v1/dataset/make")
    def make_dataset(request: MakeDatasetRequest) -> dict[str, Any]:
        from ..dataset_builder import build_dataset_from_geojson

        try:
            if service is not None:
                service._validate_paths(request.model_dump(), folder=False)
            from ..module_types import module_type_folder_name
            eff_single_mod = ("thin_film" if any(tok in str(request.tif_path).casefold() for tok in ("thin_film", "thin-film", "cdte", "first_solar")) else "crystalline_silicon") if str(request.module_type or "").strip().casefold() in {"", "auto"} else request.module_type
            request = request.model_copy(update={"module_type": eff_single_mod})
            technology_folder = module_type_folder_name(eff_single_mod)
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
                thermal_contrast_normalization=request.thermal_contrast_normalization,
                thermal_contrast_method=request.thermal_contrast_method,
                thermal_contrast_tables_only=request.thermal_contrast_tables_only,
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
            if service is not None:
                service._validate_paths(request.model_dump(), folder=True)
            return build_datasets_from_folder(
                request.source_root, request.out_dir,
                tile_width=request.tile_width, tile_height=request.tile_height,
                overlap=request.overlap, min_area_px=request.min_area_px,
                geojson_crs=request.geojson_crs,
                map_selected_classes_to_hotspot=request.map_selected_classes_to_hotspot,
                thermal_contrast_normalization=request.thermal_contrast_normalization,
                thermal_contrast_method=request.thermal_contrast_method,
                thermal_contrast_tables_only=request.thermal_contrast_tables_only,
                module_type=request.module_type,
                create_grayscale_mirror=request.create_grayscale_mirror,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    if service is not None:
        @router.post("/api/v1/dataset/make-job", status_code=202)
        def make_dataset_job(request: MakeDatasetRequest) -> dict[str, Any]:
            """Queue one dataset while preserving its orthomosaic's native CRS."""
            try:
                return service.start(request, folder=False)
            except DatasetJobBusy as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except (ValueError, PathBoundaryError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        @router.post("/api/v1/dataset/make-folder-job", status_code=202)
        def make_folder_job(request: MakeDatasetFolderRequest) -> dict[str, Any]:
            """Queue paired site folders using the existing independent-CRS builder."""
            try:
                return service.start(request, folder=True)
            except DatasetJobBusy as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except (ValueError, PathBoundaryError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc


    @router.post("/api/v1/dataset/grayscale-mirror")
    def build_standalone_grayscale_mirror(payload: dict[str, Any]) -> dict[str, Any]:
        """Create a consolidated grayscale mirror dataset with strict hosted path-jail confinement."""
        from ..filesystem import reject_linked_path_components, resolve_within_root
        from ..grayscale_dataset import GrayscaleDatasetError, create_grayscale_dataset_mirror

        src_dir = str((payload or {}).get("source_dataset_dir") or "").strip()
        out_dir = str((payload or {}).get("mirror_parent") or "").strip()
        mod_type = str((payload or {}).get("module_type") or "").strip() or None
        consolidate = bool((payload or {}).get("consolidate_classes", True))
        if not src_dir or not out_dir:
            raise HTTPException(status_code=422, detail="Provide both source_dataset_dir and mirror_parent.")
        if service is not None and service.allowed_root is not None:
            try:
                src_cand = Path(src_dir).expanduser()
                out_cand = Path(out_dir).expanduser()
                if not src_cand.is_absolute():
                    src_cand = service.allowed_root / src_cand
                if not out_cand.is_absolute():
                    out_cand = service.allowed_root / out_cand
                reject_linked_path_components(service.allowed_root, src_cand, label="Grayscale source dataset")
                src_dir = str(resolve_within_root(service.allowed_root, src_cand, label="Grayscale source dataset", must_exist=True))
                reject_linked_path_components(service.allowed_root, out_cand, label="Grayscale mirror output")
                out_dir = str(resolve_within_root(service.allowed_root, out_cand, label="Grayscale mirror output", must_exist=False))
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        try:
            res = create_grayscale_dataset_mirror(
                src_dir,
                out_dir,
                consolidate_module_type=(mod_type if consolidate else None),
            )
            return res
        except PathBoundaryError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (GrayscaleDatasetError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/dataset/export-zip")
    def download_dataset_package_zip(path: str):
        """Package and stream any generated YOLO26-OBB dataset folder as a binary .zip."""
        import tempfile
        from fastapi.responses import FileResponse
        from starlette.background import BackgroundTask
        from ..dataset_package import create_dataset_package_zip
        from ..filesystem import reject_linked_path_components, resolve_within_root

        raw_p = str(path or "").strip()
        if not raw_p:
            raise HTTPException(status_code=422, detail="Dataset path is required.")
        cand = Path(raw_p).expanduser()
        if service is not None and service.allowed_root is not None:
            try:
                if not cand.is_absolute():
                    cand = service.allowed_root / cand
                reject_linked_path_components(service.allowed_root, cand, label="Dataset export folder")
                cand = resolve_within_root(service.allowed_root, cand, label="Dataset export folder", must_exist=True)
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not cand.is_dir():
            raise HTTPException(status_code=404, detail="Dataset folder not found.")
        tmp_dir = Path(tempfile.mkdtemp(prefix="solarpv_ds_zip_"))
        try:
            pkg = create_dataset_package_zip(cand, output_path=tmp_dir / f"{cand.name}.zip")
            z_file = Path(pkg["zip_path"])
            return FileResponse(
                z_file,
                media_type="application/zip",
                filename=pkg["file_name"],
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
                background=BackgroundTask(lambda d=tmp_dir: shutil.rmtree(d, ignore_errors=True)),
            )
        except Exception as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
