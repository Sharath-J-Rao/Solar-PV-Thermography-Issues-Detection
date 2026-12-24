import os
"""ONNX checkpoint export endpoints."""
from pathlib import Path
from typing import Any, Callable
import logging

try:
    from fastapi import APIRouter, HTTPException
except ImportError:  # pragma: no cover - headless test fallback
    APIRouter = Any  # type: ignore[misc,assignment]
    class HTTPException(Exception):  # type: ignore[no-redef]
        def __init__(self, status_code: int, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

from ..filesystem import (
    PathBoundaryError,
    is_link_or_reparse_point,
    is_real_directory,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
    resolve_within_root,
)
from ..schemas import ExportONNXRequest


def _validate_onnx_export_paths(
    weights_path: str,
    output_dir_raw: str,
    *,
    app_home: Path,
    hosted_data_root: Path | None = None,
) -> tuple[Path, Path]:
    source_raw = Path(weights_path).expanduser()
    output_raw = Path(output_dir_raw).expanduser()
    if hosted_data_root is not None:
        data_root = hosted_data_root.resolve()
        models_root = (app_home / "models").resolve()
        if not source_raw.is_absolute():
            source_raw = data_root / source_raw
        if not output_raw.is_absolute():
            output_raw = data_root / output_raw
        weight_root = models_root if source_raw.is_relative_to(models_root) else data_root
        try:
            reject_linked_path_components(weight_root, source_raw, label="Source checkpoint")
            source_checked = resolve_within_root(weight_root, source_raw, label="Source checkpoint", must_exist=True)
        except (PathBoundaryError, OSError, ValueError) as exc:
            raise HTTPException(status_code=403, detail=f"Source checkpoint is outside permitted hosted directories: {exc}") from exc
        try:
            reject_linked_path_components(data_root, output_raw, label="ONNX output folder")
            output_checked = resolve_within_root(data_root, output_raw, label="ONNX output folder", must_exist=True)
        except (PathBoundaryError, OSError, ValueError) as exc:
            raise HTTPException(status_code=403, detail=f"ONNX output folder is outside SOLARPV_DATA_ROOT: {exc}") from exc
        source_raw, output_raw = source_checked, output_checked

    if is_link_or_reparse_point(source_raw):
        raise HTTPException(status_code=422, detail="The source checkpoint cannot be a symbolic link.")
    if not is_regular_nonsymlink_file(source_raw) or source_raw.suffix.lower() != ".pt":
        raise HTTPException(status_code=422, detail="Select an existing trained .pt checkpoint.")
    if is_link_or_reparse_point(output_raw) or not is_real_directory(output_raw):
        raise HTTPException(status_code=422, detail="Select an existing output folder that is not a symbolic link.")
    return source_raw.resolve(strict=True), output_raw.resolve(strict=True)


def build_router(*, state: Any, store: Any, settings: Any, app_home: Path,
                 get_training_snapshot: Callable[[], dict[str, Any]],
                 hosted_data_root: Path | None = None) -> APIRouter:
    """Reuse the application's existing locks and training state."""
    router = APIRouter()
    exported_onnx_zips: set[Path] = set()

    @router.post("/api/v1/model/export-onnx")
    def export_model_onnx(request: ExportONNXRequest) -> dict[str, Any]:
        """Export a trained .pt checkpoint to a user-selected ONNX folder."""
        import json
        import shutil
        import tempfile
        from dataclasses import asdict
        from datetime import datetime, timezone

        source, output_dir = _validate_onnx_export_paths(
            request.weights_path, request.output_dir,
            app_home=app_home, hosted_data_root=hosted_data_root,
        )
        target = output_dir / f"{source.stem}.onnx"
        metadata_path = output_dir / f"{source.stem}.onnx.metadata.json"
        if target.exists() or is_link_or_reparse_point(target) or metadata_path.exists() or is_link_or_reparse_point(metadata_path):
            raise HTTPException(
                status_code=409,
                detail=f"Export would overwrite an existing ONNX file or metadata sidecar: {target}. Choose another output folder or rename the existing files.",
            )
        training_state = get_training_snapshot()
        if training_state.get("status") in {"queued", "preparing", "running", "paused", "cancelling"}:
            raise HTTPException(status_code=409, detail="Wait for training to finish before exporting a checkpoint.")
        active_training = store.get_latest_active_job("training")
        active_inference = store.get_latest_active_job("inference")
        if active_training or active_inference:
            active = active_training or active_inference
            raise HTTPException(status_code=409, detail=f"Wait for active {active.get('kind')} job {active.get('job_id')} before exporting a checkpoint.")
        if not state.onnx_export_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Another ONNX export is already running.")
        # Hold the same lock used by inference for the whole export. This prevents
        # model export and GPU inference from competing for VRAM simultaneously.
        if not state.detection_run_lock.acquire(blocking=False):
            state.onnx_export_lock.release()
            raise HTTPException(status_code=409, detail="Wait for active inference to finish before exporting ONNX.")

        created_target = False
        metadata_created = False
        try:
            active_training = store.get_latest_active_job("training")
            active_inference = store.get_latest_active_job("inference")
            if active_training or active_inference:
                active = active_training or active_inference
                raise HTTPException(409, detail=(
                    f"Wait for active {active.get('kind')} job {active.get('job_id')} before exporting ONNX."
                ))
            from ..config import load_class_map
            from ..settings import resolve_device
            from ..yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig, resolve_trained_classes_for_checkpoint, sha256_file

            saved = settings.get()
            training = saved.get("TRAINING", {})
            detection = saved.get("DETECTION", {})
            variant = str(training.get("Variant", "yolo26m-obb"))
            device = resolve_device(str(training.get("Device", detection.get("Device", "auto"))))
            max_det = int(detection.get("MaxDetections", 1000))
            if max_det < 1:
                raise ValueError("Maximum detections setting must be at least 1.")

            # Export from a staged copy so Ultralytics writes its intermediate .onnx
            # inside a temporary subfolder, never beside or over the user's .pt file.
            with tempfile.TemporaryDirectory(prefix=".onnx_export_", dir=str(output_dir)) as stage_name:
                stage_dir = Path(stage_name)
                staged_weights = stage_dir / source.name
                shutil.copy2(source, staged_weights)
                adapter = YOLO26OBBAdapter(
                    YOLO26OBBConfig(variant=variant, device=device, max_det=max_det),
                    class_map=load_class_map(),
                    model_yaml_dir=app_home / "cache" / "model_yamls",
                )
                adapter.build_model(weights=staged_weights, strict_variant=False)
                exported_trained_classes = resolve_trained_classes_for_checkpoint(source, getattr(adapter, "model", None))
                release = adapter.export_onnx(output_path=target, opset=request.opset, dynamic=request.dynamic)
                created_target = target.is_file()
            from ..config import DEFAULT_CLASSES_PATH
            class_map = load_class_map()
            if release.class_map_hash != class_map.hash:
                class_map = load_class_map(DEFAULT_CLASSES_PATH.with_name("classes_v1.json"))
                if release.class_map_hash != class_map.hash:
                    raise ValueError("Exported checkpoint taxonomy is not recognized.")
            try:
                project = store.ensure_default_project()
                cmap = class_map
                onnx_model_id = store.register_model_version(
                    project["id"], target.stem, target, framework="onnx-export",
                    variant=release.variant, taxonomy_profile=cmap.profile, class_map_sha256=cmap.hash,
                    metadata={"source_checkpoint": str(source), "opset": request.opset,
                              "dynamic": request.dynamic, "inference_enabled": True, "inference_backend": "onnxruntime-obb",
                              "trained_classes": (list(exported_trained_classes) if exported_trained_classes else None),
                              "note": "ONNX Runtime OBB backend is enabled; validate output parity on representative site imagery before production rollout."},
                )
            except Exception:
                logging.exception("ONNX export succeeded but model registry update failed")
                onnx_model_id = None

            payload = asdict(release)
            payload.update({
                "source_checkpoint": str(source),
                "source_checkpoint_sha256": sha256_file(source),
                "onnx_path": str(target),
                "onnx_sha256": sha256_file(target),
                "opset": request.opset,
                "dynamic": bool(request.dynamic),
                "task": "obb",
                "class_count": len(class_map.model_by_index),
                "trained_classes": (list(exported_trained_classes) if exported_trained_classes else None),
                "input_size_hw": list(adapter.predict_imgsz),
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "class_map": [
                    {"index": index, "class_id": entry["class_id"], "name": entry["name"],
                     "display_name": entry["display_name"]}
                    for index, entry in sorted(class_map.model_by_index.items())
                ],
            })
            # Exclusive creation means an unexpected sidecar that appeared during
            # export is never silently overwritten.
            with metadata_path.open("x", encoding="utf-8", newline="\n") as metadata_stream:
                metadata_created = True
                json.dump(payload, metadata_stream, indent=2, ensure_ascii=False)
                metadata_stream.write("\n")
            import zipfile
            zip_target = output_dir / f"{source.stem}_onnx_package.zip"
            tmp_ox_zip = output_dir / f".{source.stem}_onnx_package.{os.getpid()}.tmp.zip"
            zip_sha = None
            try:
                with zipfile.ZipFile(tmp_ox_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                    zf.write(target, target.name)
                    zf.write(metadata_path, metadata_path.name)
                os.replace(tmp_ox_zip, zip_target)
                zip_sha = sha256_file(zip_target)
                exported_onnx_zips.add(zip_target.resolve())
            except Exception:
                tmp_ox_zip.unlink(missing_ok=True)
            return {"status": "completed", "onnx_path": str(target),
                    "metadata_path": str(metadata_path), "onnx_sha256": payload["onnx_sha256"],
                    "zip_path": str(zip_target) if zip_sha else None,
                    "zip_sha256": zip_sha,
                    "download_zip_url": f"/api/v1/model/export-onnx-zip?zip_path={zip_target}" if zip_sha else None,
                    "variant": release.variant,
                    "class_count": len(payload["class_map"]), "input_size_hw": payload["input_size_hw"],
                    "opset": request.opset, "dynamic": bool(request.dynamic),
                    "provider_note": "The ONNX Runtime OBB inference backend is available. CUDAExecutionProvider is used when installed and selected; CPUExecutionProvider is the fallback. Validate output parity on representative site imagery before production rollout.",
                    "model_id": onnx_model_id}
        except HTTPException:
            if metadata_created:
                metadata_path.unlink(missing_ok=True)
            if created_target:
                target.unlink(missing_ok=True)
            raise
        except Exception as exc:
            if metadata_created:
                metadata_path.unlink(missing_ok=True)
            if created_target:
                target.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=f"ONNX export failed: {type(exc).__name__}: {exc}") from exc
        finally:
            state.detection_run_lock.release()
            state.onnx_export_lock.release()


    @router.get("/api/v1/model/export-onnx-zip", response_model=None)
    def download_exported_onnx_zip(zip_path: str):
        from fastapi.responses import FileResponse
        raw_z = Path(str(zip_path or "").strip()).expanduser()
        if hosted_data_root is not None:
            try:
                data_root = hosted_data_root.resolve()
                if not raw_z.is_absolute():
                    raw_z = data_root / raw_z
                reject_linked_path_components(data_root, raw_z, label="ONNX package ZIP")
                raw_z = resolve_within_root(data_root, raw_z, label="ONNX package ZIP", must_exist=True)
            except (PathBoundaryError, OSError, ValueError) as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        else:
            try:
                resolved_desktop_z = raw_z.resolve(strict=False)
            except OSError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            in_app_home = False
            try:
                resolved_desktop_z.relative_to(app_home.resolve())
                in_app_home = True
            except ValueError:
                in_app_home = False
            in_configured_runs = False
            try:
                runs_cfg = str((settings.get() or {}).get("TRAINING", {}).get("RunsDir") or "").strip()
                if runs_cfg:
                    resolved_desktop_z.relative_to(Path(runs_cfg).expanduser().resolve())
                    in_configured_runs = True
            except (OSError, ValueError):
                in_configured_runs = False
            if not in_app_home and not in_configured_runs and resolved_desktop_z not in exported_onnx_zips:
                raise HTTPException(status_code=403, detail="ONNX package ZIP path is outside allowed export locations.")
        if is_link_or_reparse_point(raw_z) or not is_regular_nonsymlink_file(raw_z) or raw_z.suffix.lower() != ".zip":
            raise HTTPException(status_code=404, detail="ONNX package ZIP not found.")
        return FileResponse(
            raw_z.resolve(strict=True),
            media_type="application/zip",
            filename=raw_z.name,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    return router
