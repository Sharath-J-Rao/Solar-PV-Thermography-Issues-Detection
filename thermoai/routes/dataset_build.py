"""Dataset build, batch GeoJSON dataset creation, and dataset inspection HTTP routes."""
import uuid
import threading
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

    @router.post("/api/v1/dataset/discover-pairs")
    def discover_make_dataset_pairs(payload: dict[str, Any]) -> dict[str, Any]:
        """Fast preview of all orthomosaic + GeoJSON pairs in a folder (or multi-file selection) for Make Dataset."""
        from ..dataset_builder import DatasetBuildError, _module_type_for_source_pair, discover_orthomosaic_geojson_pairs
        from ..filesystem import reject_linked_path_components, resolve_within_root
        from ..module_types import normalize_module_type

        body = payload or {}
        src_root = str(body.get("source_root") or "").strip()
        if not src_root:
            raise HTTPException(status_code=422, detail="Provide a Batch source folder first.")
        master_geo = str(body.get("master_geojson_path") or "").strip() or None
        raw_mod = str(body.get("module_type") or "").strip()
        fallback_mod = None
        if raw_mod and raw_mod.casefold() not in {"auto", ""}:
            try:
                fallback_mod = normalize_module_type(raw_mod, allow_mixed=False)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        sel_tifs = [str(p).strip() for p in (body.get("selected_tif_paths") or []) if str(p).strip()] or None
        if service is not None and service.allowed_root is not None:
            try:
                for lbl, val in (("source_root", src_root), *(("master_geojson_path", master_geo) for _ in (1,) if master_geo)):
                    c_p = Path(str(val)).expanduser()
                    if not c_p.is_absolute():
                        c_p = service.allowed_root / c_p
                    reject_linked_path_components(service.allowed_root, c_p, label=lbl)
                    res_p = resolve_within_root(service.allowed_root, c_p, label=lbl, must_exist=True)
                    if lbl == "source_root":
                        src_root = str(res_p)
                    else:
                        master_geo = str(res_p)
                if sel_tifs:
                    norm_sels = []
                    for sp in sel_tifs:
                        cp = Path(sp).expanduser()
                        if not cp.is_absolute():
                            cp = service.allowed_root / cp
                        reject_linked_path_components(service.allowed_root, cp, label="selected_tif_paths")
                        norm_sels.append(str(resolve_within_root(service.allowed_root, cp, label="selected_tif_paths", must_exist=True)))
                    sel_tifs = norm_sels
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        try:
            disc = discover_orthomosaic_geojson_pairs(
                src_root,
                target_module_type=fallback_mod,
                master_geojson_path=master_geo,
                allow_folder_master_geojson=True,
                selected_tif_paths=sel_tifs,
            )
            root_p = Path(disc["source_root"])
            enriched = []
            skipped = list(disc.get("skipped_folders") or [])
            for idx_p, pair in enumerate(disc.get("pairs") or [], start=1):
                pm, reason = _module_type_for_source_pair(root_p, pair, fallback_mod or "crystalline_silicon")
                if pm is None:
                    skipped.append({"folder": pair["source_folder"], "relative_folder": pair["relative_folder"], "reason": reason or "Unknown technology"})
                    continue
                tif_p = Path(pair["tif_path"])
                geo_p = Path(pair["geojson_path"])
                rel_f = pair.get("relative_folder") or "."
                enriched.append({
                    "site_index": idx_p,
                    "site_label": f"{rel_f}/{tif_p.name}" if rel_f != "." else tif_p.name,
                    "tif_path": str(tif_p),
                    "tif_name": tif_p.name,
                    "geojson_path": str(geo_p),
                    "geojson_name": geo_p.name,
                    "module_type": pm,
                    "relative_folder": rel_f,
                })
            return {
                "source_root": disc["source_root"],
                "pair_count": len(enriched),
                "pairs": enriched,
                "skipped_count": len(skipped),
                "skipped_folders": skipped,
                "filtered_technology_folders": disc.get("filtered_technology_folders") or [],
            }
        except DatasetBuildError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/dataset/make")
    def make_dataset(request: MakeDatasetRequest) -> dict[str, Any]:
        from ..dataset_builder import build_dataset_from_geojson

        # Make Data is CPU/disk-only and stages outputs atomically in .building directories,
        # so it is permitted alongside active training and inference runs.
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

        # Folder Make Data runs safely in parallel with active training or inference.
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
                master_geojson_path=request.master_geojson_path,
                allow_folder_master_geojson=request.allow_folder_master_geojson,
                create_grayscale_mirror=request.create_grayscale_mirror,
                selected_tif_paths=request.selected_tif_paths,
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

    @router.get("/api/v1/dataset/export-zip", response_model=None)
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
        from ..filesystem import is_link_or_reparse_point
        if is_link_or_reparse_point(cand):
            raise HTTPException(status_code=403, detail="Dataset export folder cannot be a symbolic link or reparse point.")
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


    import time as _ds_time
    _ds_zip_lock = threading.Lock()
    _ds_zip_tasks: dict[str, dict[str, Any]] = {}

    def _sweep_expired_ds_zips(now_mono: float) -> None:
        for _tid, _trec in list(_ds_zip_tasks.items()):
            if now_mono - float(_trec.get("created_mono", now_mono)) > 3600.0 and _trec.get("status") != "running":
                _ds_zip_tasks.pop(_tid, None)
                _tdir = _trec.get("tmp_dir")
                if _tdir:
                    shutil.rmtree(str(_tdir), ignore_errors=True)

    @router.post("/api/v1/dataset/export-zip/start", status_code=202)
    def start_async_dataset_zip_export(payload: dict[str, Any]) -> dict[str, Any]:
        """Start background dataset .zip creation to avoid HTTP reverse-proxy timeouts on multi-GB datasets."""
        import tempfile
        from ..dataset_package import create_dataset_package_zip
        from ..filesystem import reject_linked_path_components, resolve_within_root

        raw_p = str((payload or {}).get("path") or "").strip()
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

        task_id = f"dszip-{uuid.uuid4().hex[:10]}"
        tmp_dir = Path(tempfile.mkdtemp(prefix="solarpv_ds_zip_async_"))
        rec: dict[str, Any] = {
            "task_id": task_id,
            "status": "running",
            "zip_path": None,
            "file_name": f"{cand.name}.zip",
            "tmp_dir": str(tmp_dir),
            "created_mono": _ds_time.monotonic(),
            "error": None,
        }
        with _ds_zip_lock:
            _sweep_expired_ds_zips(_ds_time.monotonic())
            _ds_zip_tasks[task_id] = rec

        def _bg_zip() -> None:
            try:
                pkg = create_dataset_package_zip(cand, output_path=tmp_dir / f"{cand.name}.zip")
                with _ds_zip_lock:
                    rec["status"] = "completed"
                    rec["zip_path"] = pkg["zip_path"]
                    rec["file_name"] = pkg["file_name"]
                    rec["file_size_bytes"] = pkg["file_size_bytes"]
                    rec["sha256"] = pkg["sha256"]
            except Exception as exc:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                shutil.rmtree(str(tmp_dir), ignore_errors=True)
                with _ds_zip_lock:
                    rec["status"] = "failed"
                    rec["error"] = str(exc)
                    rec["tmp_dir"] = ""

        threading.Thread(target=_bg_zip, name=f"solarpv-{task_id}", daemon=True).start()
        return {
            "task_id": task_id,
            "status": "running",
            "status_url": f"/api/v1/dataset/export-zip/status/{task_id}",
            "download_url": f"/api/v1/dataset/export-zip/download/{task_id}",
        }

    @router.get("/api/v1/dataset/export-zip/status/{task_id}")
    def get_async_dataset_zip_status(task_id: str) -> dict[str, Any]:
        with _ds_zip_lock:
            _sweep_expired_ds_zips(_ds_time.monotonic())
            rec = _ds_zip_tasks.get(task_id)
            if rec is None:
                raise HTTPException(status_code=404, detail="Dataset ZIP task not found.")
            return {k: v for k, v in rec.items() if k not in {"tmp_dir", "zip_path"}}

    @router.get("/api/v1/dataset/export-zip/download/{task_id}", response_model=None)
    def download_async_dataset_zip(task_id: str):
        from fastapi.responses import FileResponse
        from starlette.background import BackgroundTask
        with _ds_zip_lock:
            rec = _ds_zip_tasks.get(task_id)
            if rec is None or rec.get("status") != "completed" or not rec.get("zip_path"):
                raise HTTPException(status_code=404, detail="Dataset ZIP is not ready yet.")
            z_file = Path(str(rec["zip_path"]))
            fname = str(rec.get("file_name") or z_file.name)
            tdir_str = str(rec.get("tmp_dir") or "")
            _ds_zip_tasks.pop(task_id, None)
        if not z_file.is_file():
            if tdir_str:
                shutil.rmtree(tdir_str, ignore_errors=True)
            raise HTTPException(status_code=404, detail="Dataset ZIP file expired.")
        bg = BackgroundTask(lambda d=tdir_str: shutil.rmtree(d, ignore_errors=True)) if tdir_str else None
        return FileResponse(z_file, media_type="application/zip", filename=fname, headers={"Cache-Control": "no-store"}, background=bg)

    return router
