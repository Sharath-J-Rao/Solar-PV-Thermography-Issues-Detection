# Implementation log — v2.1.10.5

## Protected baseline
This build is based on the production-integration work copy and preserves the delivered v2.1.10.2 feature baseline:
- 41-class taxonomy and existing class IDs/order.
- YOLO26-OBB N/S/M/L/X selection, seven optimizer choices and both virtual split strategies.
- Folder-level selective supervision.
- Negative Samples region clipping for arbitrary images.
- GeoTIFF Negative Samples window reads and 1024×1024 tiling with overlap and georeferencing preservation.
- Option 2 raw-image-primary inference with orthomosaic gap-fill.
- Existing annotation/OBB editor, tiling, georeferencing and export components.

## Production integration work present in this build
- SQLite schema version 4: 41-class index range 0–40; current taxonomy profile accepted; training run mode; datasets, model versions, jobs, run-assets, exports and review-annotation records.
- Inference jobs/runs and their results are persisted, with in-flight jobs marked interrupted on service restart (the jobs are not resumed automatically).
- Reviewer decisions and notes are persisted with an audit event.
- Training runs, dataset metadata and model artifacts are registered against project/run/job records.
- Export artifacts are registered with path and hash metadata.
- Severity was removed from active review, API and export contracts. No severity field is used in normal operation.
- A backend endpoint and training-source inclusion path exist for reviewed missed issues.

## v2.1.10.5 correction
- Fixed an Option 2 completion-manifest `NameError`: the raw image count now uses the function's `raw_image_paths` input rather than an undefined `raw_paths` variable.
- Bumped package/API/launcher version identifiers to 2.1.10.5.

## Known incomplete items (not represented as complete)
- The Detect & Review UI does not yet expose the action that submits the existing manually drawn OBB to the reviewed-missed-issues endpoint.
- The current reviewed-missed-issue endpoint uses a separate sample exporter module. This still needs consolidation with the established annotation exporter to avoid parallel annotation export logic.
- Training currently runs within the API process; dedicated child-process isolation and automatic resumption of interrupted jobs are not implemented.
- ONNX export exists, but ONNX Runtime is not yet the active production inference backend for Detect & Review.
- LightGlue and PyCOLMAP localization are not integrated. Current registration remains the existing OpenCV/calibration-based route.
- Vendor-specific radiometric decoder validation and the future external company production-platform adapter remain pending.

## Verification boundary
See `VALIDATION_v2.1.10.5.md`. The full automated test suite was intentionally not run and no test files were changed.
