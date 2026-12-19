# SolarPV v2.1.10.58 — ONNX Artifact Detection Registration Fix

## Included
- **ONNX export-to-detection framework compatibility (`thermoai/store.py`):**
  - Exported ONNX artifacts are registered with `framework="onnx-export"`, whereas `run_detection()` registers `.onnx` weights with `framework="onnxruntime-yolo26-obb"`.
  - `register_model_version()` now recognizes compatible ONNX family tags (`onnx-export` and `onnxruntime-yolo26-obb`) for the same artifact digest/path and promotes `framework` to `onnxruntime-yolo26-obb` when used for ONNX inference, while still rejecting incompatible framework mismatches (such as `ultralytics-yolo26-obb` vs `onnxruntime-yolo26-obb`).
