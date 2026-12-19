# Engineering audit — v2.1.10.32

## Scope

Regression follow-up to `.31`, focused on the test failures observed when the full suite was first executed and on strengthening validation at the public training API boundary.

## Findings resolved in this increment

| Finding | `.32` status | Evidence |
|---|---|---|
| Invalid standalone one-class training YAML was accepted with HTTP 202 and failed later in the child process | Resolved | Public route now loads and validates standalone YAML class names before worker launch; regression test verifies HTTP 422 and that no active job/lock is left |
| Missing standalone training YAML could enter the worker launcher before file validation | Resolved | Added synchronous file existence check and regression test |
| Geographic CRS error text did not match the existing test contract | Resolved | Error now explicitly says geographic CRS is unsupported; test passes |
| Geocentric CRS should never be used for planar area calculation | Covered | Added regression assertion for EPSG:4978 |

## Full test suite

`PYTHONPATH="$PWD" python -m pytest -q`

- 125 passed
- 3 skipped (optional `ultralytics` dependency not installed)
- 58 warnings (primarily FastAPI `on_event` deprecations and synthetic raster georeferencing warnings)

## Carried-forward architectural gaps

- Inference worker still creates the full FastAPI app; headless runtime extraction remains open.
- Warm persistent inference process is not implemented.
- CUDA/TensorRT optional installer and dependency environment handling remain incomplete; hardware provider parity has not been performed.
- Registration is not yet converted to the proposed bounded parallel feature-matching workflow.
- Multimodal RGB/reflectance/DSM model input contract is not implemented; current OBB model remains 3-channel.
- Calibrated PIX4Dmapper / PIX4Dmatic / Metashape projection remains deferred.

## Acceptance boundary

This is source-level test validation only. No model inference, training, Testing Data, CUDA/DirectML/TensorRT runtime, Windows/OneDrive clean-machine test, photogrammetry calibration or production-site acceptance was performed.
