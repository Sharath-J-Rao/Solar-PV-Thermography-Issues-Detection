# Validation record — v2.1.10.58

- `compileall` across `thermoai/` and `tests/`: passed (`0` syntax errors).
- Verified `register_model_version()` allows registering an `onnx-export` model artifact under `onnxruntime-yolo26-obb` during detection and still raises `StoreError` for incompatible frameworks (`ultralytics-yolo26-obb` vs `onnxruntime-yolo26-obb`).
- ZIP `testzip()` integrity check on `SolarPV_v2_1_10_58.zip`: passed.
