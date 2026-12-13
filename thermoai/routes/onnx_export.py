"""ONNX checkpoint export endpoints."""
from pathlib import Path
from typing import Any, Callable
import logging

from fastapi import APIRouter, HTTPException
from ..schemas import ExportONNXRequest


def build_router(*, state: Any, store: Any, settings: Any, app_home: Path,
                 get_training_snapshot: Callable[[], dict[str, Any]]) -> APIRouter:
    """Reuse the application's existing locks and training state."""
    router = APIRouter()

    @router.post("/api/v1/model/export-onnx")
    def export_model_onnx(request: ExportONNXRequest) -> dict[str, Any]:
        """Export a trained .pt checkpoint to a user-selected ONNX folder."""
        import json
        import shutil
        import tempfile
        from dataclasses import asdict
        from datetime import datetime, timezone

        source_raw = Path(request.weights_path).expanduser()
        output_raw = Path(request.output_dir).expanduser()
        if source_raw.is_symlink():
            raise HTTPException(status_code=422, detail="The source checkpoint cannot be a symbolic link.")
        if not source_raw.is_file() or source_raw.suffix.lower() != ".pt":
            raise HTTPException(status_code=422, detail="Select an existing trained .pt checkpoint.")
        if output_raw.is_symlink() or not output_raw.is_dir():
            raise HTTPException(status_code=422, detail="Select an existing output folder that is not a symbolic link.")
        source = source_raw.resolve(strict=True)
        output_dir = output_raw.resolve(strict=True)
        target = output_dir / f"{source.stem}.onnx"
        metadata_path = output_dir / f"{source.stem}.onnx.metadata.json"
        if target.exists() or target.is_symlink() or metadata_path.exists() or metadata_path.is_symlink():
            raise HTTPException(
                status_code=409,
                detail=f"Export would overwrite an existing ONNX file or metadata sidecar: {target}. Choose another output folder or rename the existing files.",
            )
        training_state = get_training_snapshot()
        if training_state.get("status") in {"preparing", "running"}:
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
            from ..yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig, sha256_file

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
                adapter.build_model(weights=staged_weights)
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
                    variant=variant, taxonomy_profile=cmap.profile, class_map_sha256=cmap.hash,
                    metadata={"source_checkpoint": str(source_raw.resolve()), "opset": request.opset,
                              "dynamic": request.dynamic, "inference_enabled": True, "inference_backend": "onnxruntime-obb",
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
            return {"status": "completed", "onnx_path": str(target),
                    "metadata_path": str(metadata_path), "onnx_sha256": payload["onnx_sha256"],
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

    return router
