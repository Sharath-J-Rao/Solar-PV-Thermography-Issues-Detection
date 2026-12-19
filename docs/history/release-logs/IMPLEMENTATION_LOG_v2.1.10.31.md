# Implementation log — v2.1.10.31

## 1. NoData tile skip

- Added `InferenceConfig.nodata_skip_fraction` (default `0.01`, validated) to skip orthomosaic windows where fewer than 1% of pixels contain valid data.
- For Rasterio's per-band validity arrays, a pixel is considered valid when at least one selected display band is valid.
- Fully/near-empty windows are not sent to the detector and are not counted as failures. If every tile is skipped, the asset is marked `inference_error` with an explicit NoData message rather than being mislabeled `clean`.
- Added `skipped_nodata_tile_count` to `AssetInferenceResult` and included it in API/export metadata separately from `processed_tile_count` and `failed_tile_count`.

## 2. ONNX contract validation

- `ONNXDetector.infer_raw()` now validates the channel axis against the loaded ONNX input contract rather than hardcoding three channels in the generic tensor wrapper.
- The OBB adapter intentionally continues to require 3-channel RGB because the current deployed YOLO26-OBB model/training pipeline is 3-channel. This change does not claim four-band or multimodal model support.
- `max_det` is reconciled with a fixed end-to-end OBB output dimension (7 values per detection) when exposed by ONNX output metadata. A raw YOLO grid dimension is not incorrectly treated as `max_det`.
- Embedded ONNX metadata read failures now emit a warning before the sidecar fallback is used.

## 3. Regression test-module maintenance

- Updated `test_settings_persistence.py` to inspect the canonical `Launch_Solar_PV_Thermography_Detection_App.bat` retained in `.30`.
- Updated the backup, restore and support-bundle exception-message expectations in `test_production_security_acceptance.py` to match the actual hardened errors.
- Added a three-overlapping-tile case to `test_obb_tiling_geo.py` to exercise the deduplication metadata replacement path.
- Test files were edited as requested. No tests were executed.

## 4. Carried forward

- `.29` Webapp & Inference audit changes and `.30` Regression Analysis source changes remain present.
- Testing Data was not accessed or modified.
- No training, inference, GPU or photogrammetry operation was run.

## 5. Still open

- Extracting inference execution from the full FastAPI `create_app()` closure into a headless runtime module; this is a larger dependency-boundary refactor and is not claimed complete here.
- Full 4+ channel / RGB / reflectance modality bundles require a model/training contract and are not enabled by merely generalizing the low-level ONNX tensor validator.
- Windows/OneDrive clean-machine acceptance, CUDA/DirectML parity and production throughput/accuracy acceptance remain external.
- Photogrammetry calibration/projection for PIX4Dmapper, PIX4Dmatic and Metashape remains deferred.
