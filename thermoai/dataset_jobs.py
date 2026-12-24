"""Persisted, bounded Make Data worker that reuses the existing native-CRS dataset builder.

Desktop remains synchronous by default; hosted and MCP clients can opt into jobs.
No duplicate tile/label/preprocessing implementation is introduced here.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .dataset_control import DatasetBuildCancelled
from .filesystem import (PathBoundaryError, is_link_or_reparse_point,
                         reject_linked_path_components, resolve_within_root, validate_private_directory)
from .module_types import module_type_folder_name
from .schemas import MakeDatasetFolderRequest, MakeDatasetRequest
from .store import SQLiteStore, StoreError, process_identity_for_pid


class DatasetJobBusy(RuntimeError):
    """A Make Data worker is already active in this API process."""


class DatasetJobService:
    """One CPU-oriented dataset job at a time, persisted in the existing job ledger."""

    def __init__(self, store: SQLiteStore, app_home: Path, *, allowed_root: Path | None = None):
        self.store = store
        self.app_home = Path(app_home).resolve()
        self.allowed_root = Path(allowed_root).resolve() if allowed_root is not None else None
        self._lock = threading.Lock()
        self._active_id: str | None = None
        self._worker: threading.Thread | None = None
        self._shutdown = threading.Event()
        cache_root = self.app_home / "cache"
        self.worker_root = cache_root / "dataset_workers"
        if is_link_or_reparse_point(cache_root) or is_link_or_reparse_point(self.worker_root):
            raise PathBoundaryError("Make Data worker directory cannot be a link or reparse point.")
        self.worker_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        validate_private_directory(self.worker_root)
        reject_linked_path_components(self.app_home, self.worker_root, label="Make Data worker directory")

    def _validate_paths(self, payload: dict[str, Any], *, folder: bool) -> None:
        """Enforce hosted confinement even for callers bypassing HTTP middleware."""
        if self.allowed_root is None:
            return
        keys = (("source_root", "out_dir", "master_geojson_path") if payload.get("master_geojson_path") else ("source_root", "out_dir")) if folder else ("tif_path", "geojson_path", "out_dir")
        for sel_p in (payload.get("selected_tif_paths") or ()) if folder else ():
            if str(sel_p).strip():
                raw_s = Path(str(sel_p)).expanduser()
                if not raw_s.is_absolute():
                    raise PathBoundaryError("Hosted Make Data selected_tif_paths must be absolute data-root paths.")
                reject_linked_path_components(self.allowed_root, raw_s, label="selected_tif_paths")
                resolve_within_root(self.allowed_root, raw_s, label="selected_tif_paths", must_exist=True)
        for key in keys:
            raw = Path(str(payload[key])).expanduser()
            if not raw.is_absolute():
                raise PathBoundaryError(f"Hosted Make Data {key} must be an absolute data-root path.")
            reject_linked_path_components(self.allowed_root, raw, label=key)
            resolve_within_root(self.allowed_root, raw, label=key,
                                must_exist=(key != "out_dir"))
        # Validate derived technology and grayscale output buckets too; a child
        # symlink must not redirect hosted writes outside SOLARPV_DATA_ROOT.
        output = Path(str(payload["out_dir"])).expanduser()
        if folder:
            buckets = ("poly", "thin_film", "other")
            derived = [output / bucket for bucket in buckets]
            if payload.get("create_grayscale_mirror"):
                derived.extend(output / "gray scale" / bucket for bucket in buckets)
        else:
            _raw_pm = str(payload.get("module_type") or "crystalline_silicon").strip()
            _eff_pm = ("thin_film" if any(tok in str(payload.get("tif_path") or "").casefold() for tok in ("thin_film", "thin-film", "cdte", "first_solar")) else "crystalline_silicon") if _raw_pm.casefold() in {"", "auto"} else _raw_pm
            bucket = module_type_folder_name(_eff_pm)
            derived = [output / bucket]
            if payload.get("create_grayscale_mirror"):
                derived.append(output / "gray scale" / bucket)
        for path in derived:
            reject_linked_path_components(self.allowed_root, path, label="Make Data output bucket")
            resolve_within_root(self.allowed_root, path, label="Make Data output bucket")

    def start(self, request: MakeDatasetRequest | MakeDatasetFolderRequest, *, folder: bool) -> dict[str, Any]:
        """Atomically claim the local worker slot and persist the request before dispatch."""
        if folder != isinstance(request, MakeDatasetFolderRequest):
            raise ValueError("Make Data job mode and request type do not match.")
        if self._shutdown.is_set():
            raise DatasetJobBusy("Make Data worker is stopping.")
        payload = request.model_dump()
        # Prevent untrusted explicit source CRS overrides from altering native output CRS.
        # A source-GeoJSON override affects only the input coordinate interpretation.
        # Each raster still supplies its own target CRS during conversion.
        self._validate_paths(payload, folder=folder)
        with self._lock:
            if self._shutdown.is_set():
                raise DatasetJobBusy("Make Data worker is stopping.")
            if self._active_id is not None:
                raise DatasetJobBusy("Another Make Data job is active; inspect its status first.")
            job_id = uuid.uuid4().hex
            project = self.store.ensure_default_project()
            try:
                self.store.create_job(job_id, project["id"], None, "dataset", payload,
                                      message="Make Data queued.", exclusive_kind="dataset")
            except StoreError as exc:
                raise DatasetJobBusy(str(exc)) from exc
            try:
                owner_metadata = {"worker_type": "dataset_process",
                                  "worker_pid": os.getpid(),
                                  "worker_identity": process_identity_for_pid(os.getpid())}
                self.store.update_job(job_id, progress=owner_metadata)
                worker = threading.Thread(
                    target=self._run, args=(job_id, payload, folder, owner_metadata),
                    name=f"make-data-{job_id[:8]}", daemon=True,
                )
                self._active_id = job_id
                self._worker = worker
                worker.start()
            except Exception as exc:
                self._active_id = None
                self._worker = None
                try:
                    self.store.update_job(
                        job_id, status="failed", phase="startup",
                        message="Make Data worker could not start.",
                        error={"type": type(exc).__name__, "message": str(exc)},
                    )
                except Exception:
                    logging.getLogger(__name__).exception(
                        "Could not mark Make Data startup failure; job %s may need recovery.", job_id,
                    )
                raise
        return {"job_id": job_id, "project_id": project["id"], "kind": "dataset",
                "status": "queued", "message": "Make Data queued.",
                "status_url": f"/api/v1/jobs/{job_id}/status"}

    def _run(self, job_id: str, payload: dict[str, Any], folder: bool,
             owner_metadata: dict[str, Any]) -> None:
        cancel_file = self.worker_root / f"{job_id}.cancel"
        last_progress: tuple[str, int] | None = None
        last_write = 0.0

        def check_cancel() -> None:
            if self._shutdown.is_set():
                raise DatasetBuildCancelled("Make Data worker shutdown requested.")
            if is_link_or_reparse_point(cancel_file):
                raise DatasetBuildCancelled("Make Data cancellation path became unsafe.")
            if cancel_file.exists():
                raise DatasetBuildCancelled("Make Data cancelled before dataset publication.")

        def on_progress(stage: str, current: int, total: int) -> None:
            nonlocal last_progress, last_write
            check_cancel()
            total = max(1, int(total))
            current = min(total, max(0, int(current)))
            now = time.monotonic()
            marker = (stage, current * 100 // total)
            if marker == last_progress or (last_progress is not None
                    and stage == last_progress[0] and now - last_write < 0.8):
                return
            snapshot = self.store.get_job_status(job_id) or {}
            progress = dict(snapshot.get("progress") or {})
            progress.update({"stage": stage, "current": current, "total": total,
                             "percent": round(100.0 * current / total, 2),
                             "cancel_file": str(cancel_file)})
            self.store.update_job(job_id, status="running", phase=stage,
                                  message=f"Make Data {stage}: {current}/{total}",
                                  progress=progress)
            last_progress = marker
            last_write = now

        try:
            # Raster dependencies are loaded in the worker, not the API startup path.
            from .dataset_builder import build_dataset_from_geojson, build_datasets_from_folder
            check_cancel()
            self._validate_paths(payload, folder=folder)
            self.store.update_job(job_id, status="running", phase="preparing",
                                  message="Validating Make Data inputs.",
                                  progress={**owner_metadata, "stage": "preparing", "percent": 0,
                                            "cancel_file": str(cancel_file)})
            accel_active = (
                self.store.get_latest_active_job_status("inference") is not None
                or self.store.get_latest_active_job_status("training") is not None
            )
            parallel_worker_cap = max(1, min(4, (os.cpu_count() or 4) // 2)) if accel_active else None
            if folder:
                request = MakeDatasetFolderRequest.model_validate(payload)
                result = build_datasets_from_folder(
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
                    cancel_check=check_cancel, progress_callback=on_progress,
                    max_workers=parallel_worker_cap,
                    selected_tif_paths=request.selected_tif_paths,
                )
            else:
                request = MakeDatasetRequest.model_validate(payload)
                eff_single_mod = ("thin_film" if any(tok in str(request.tif_path).casefold() for tok in ("thin_film", "thin-film", "cdte", "first_solar")) else "crystalline_silicon") if str(request.module_type or "").strip().casefold() in {"", "auto"} else request.module_type
                request = request.model_copy(update={"module_type": eff_single_mod})
                technology_folder = module_type_folder_name(eff_single_mod)
                result = build_dataset_from_geojson(
                    request.tif_path, request.geojson_path,
                    Path(request.out_dir).expanduser() / technology_folder,
                    tile_width=request.tile_width, tile_height=request.tile_height,
                    overlap=request.overlap, min_area_px=request.min_area_px,
                    geojson_crs=request.geojson_crs,
                    include_background_tiles=request.include_background_tiles,
                    map_selected_classes_to_hotspot=request.map_selected_classes_to_hotspot,
                    thermal_contrast_normalization=request.thermal_contrast_normalization,
                    thermal_contrast_method=request.thermal_contrast_method,
                    thermal_contrast_tables_only=request.thermal_contrast_tables_only,
                    module_type=request.module_type,
                    grayscale_mirror_parent=(
                        Path(request.out_dir).expanduser() / "gray scale" / technology_folder
                        if request.create_grayscale_mirror else None),
                    cancel_check=check_cancel, progress_callback=on_progress,
                    max_workers=parallel_worker_cap,
                )
            # Report partial batches accurately; never treat failed/skipped pairs as complete.
            outcome = result.get("status", "completed")
            status = "completed" if outcome in {"completed", "partial"} else "failed"
            # Local desktop sessions write dataset folders directly to the user's disk; skip
            # redundant multi-minute post-build .zip compression (hosted clients use on-demand
            # /api/v1/dataset/export-zip/start when downloading, or pre-package single-site hosted runs).
            if status == "completed" and self.allowed_root is not None and result.get("dataset_dir"):
                try:
                    from .dataset_package import create_dataset_package_zip
                    ds_target_dir = Path(str(result["dataset_dir"])).expanduser()
                    if ds_target_dir.is_dir() and not is_link_or_reparse_point(ds_target_dir):
                        exports_dir = self.app_home / "cache" / "dataset_exports"
                        exports_dir.mkdir(parents=True, exist_ok=True)
                        z_out = exports_dir / f"dataset_{job_id[:10]}.zip"
                        z_meta = create_dataset_package_zip(ds_target_dir, output_path=z_out)
                        result["dataset_zip"] = {
                            **z_meta,
                            "download_url": f"/api/v1/dataset/export-zip?path={ds_target_dir}",
                        }
                except Exception:
                    logging.getLogger(__name__).debug("Make Data binary ZIP packaging skipped safely", exc_info=True)
            message = ("Make Data completed." if outcome == "completed" else
                       "Make Data partially completed; review failed or skipped folders."
                       if outcome == "partial" else
                       "Make Data finished without successful datasets.")
            self.store.update_job(job_id, status=status, phase="finished",
                                  message=message,
                                  progress={**owner_metadata, "stage": "finished", "percent": 100},
                                  result=result)
            self._notify_run_stopped(job_id, status=status, payload=payload, message=message)
        except DatasetBuildCancelled:
            cancel_msg = "Make Data cancelled; unfinished staging removed. Completed site datasets remain."
            self.store.update_job(job_id, status="cancelled", phase="cancelled", message=cancel_msg)
            self._notify_run_stopped(job_id, status="cancelled", payload=payload, message=cancel_msg)
        except Exception as exc:
            logging.getLogger(__name__).exception("Make Data job %s failed", job_id)
            fail_msg = f"Make Data failed: {type(exc).__name__}: {exc}"
            self.store.update_job(job_id, status="failed", phase="failed",
                                  message="Make Data failed; inspect the job error.",
                                  error={"type": type(exc).__name__, "message": str(exc)})
            self._notify_run_stopped(job_id, status="failed", payload=payload, message=fail_msg)
        finally:
            # This process must release only its own cancellation marker. The
            # surviving API worker may still be using the same shared directory.
            try:
                if cancel_file.exists() and not is_link_or_reparse_point(cancel_file):
                    cancel_file.unlink()
            except OSError:
                logging.getLogger(__name__).warning("Could not clear Make Data cancellation marker.", exc_info=True)
            with self._lock:
                if self._active_id == job_id:
                    self._active_id = None
                    self._worker = None

    def _notify_run_stopped(self, job_id: str, *, status: str, payload: dict[str, Any], message: str) -> None:
        try:
            from . import email_delivery as _mail
            if _mail.enabled(self.app_home) and _mail.configured(self.app_home):
                target_label = Path(str(payload.get("out_dir") or payload.get("source_root") or payload.get("tif_path") or "dataset")).name
                _mail.enqueue_run_stopped(
                    self.app_home,
                    job_id,
                    kind="dataset",
                    status=status,
                    run_name=target_label,
                    message=message,
                )
        except Exception:
            logging.getLogger(__name__).debug("Make Data run-stopped email alert skipped", exc_info=True)

    def shutdown(self) -> None:
        """Stop at the next cooperative boundary; interrupted jobs are recovered on restart."""
        self._shutdown.set()
        with self._lock:
            worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=3.0)
