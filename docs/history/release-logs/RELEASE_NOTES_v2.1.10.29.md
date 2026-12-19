# Release notes — v2.1.10.29

## Full Webapp & Inference audit remediation

- Corrected multi-overlap OBB deduplication and reduced duplicate geometry comparisons with STRtree indexing.
- Fixed image-detection ZIP run association and virtual dataset cache cleanup.
- Corrected ONNX OBB boundary restoration, PyTorch RGBA conversion and configured rectangular inference handling.
- Added partial-tile error reporting and processed/failed tile counts.
- Fixed inclusive edge-touching OBB export bounds.
- Bounded ONNX dynamic batches, validated maximum detections and cached model session metadata.
- Added lightweight job status polling, asynchronous training start and asynchronous reviewed-image ZIP regeneration.
- Added bounded orthomosaic tile prefetch and reduced standard-image/raster startup memory and I/O.
- Improved raw-batch cancellation and provider failure abort behavior.
- Cached CRS transforms, added projected-unit area conversion, limited COLMAP SfM diagnostics and evicted LightGlue models after registration.
- Prevented Scan & Prepare from modifying source dataset images, labels or image lists.
- Added 100-row Detect & Review pagination and more operational logging.

## Deliberate scope boundary

- Regression Analysis Report fixes are not part of this increment and will be handled next.
- PIX4Dmapper, PIX4Dmatic and Metashape calibration/projection are deferred until after the regression audit.
- No testing, test-file changes or Testing Data access was performed.
- Hardware and Windows acceptance remain external requirements.
