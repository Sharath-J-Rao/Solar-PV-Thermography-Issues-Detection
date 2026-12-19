# Implementation log — v2.1.10.29

## Scope

This increment resolves the source-code findings in the **v2.1.10.28 Full Webapp & Inference Production Audit**. It is the first audit pass only. The separate Regression Analysis Report is deliberately reserved for the next increment. Photogrammetry (#15) remains deferred until both audit PDFs have been addressed.

## Changes made

### 1. Inference and geometry correctness

- Replaced object-identity metadata lookup in tile deduplication with parallel geometry/metadata arrays. Three or more overlapping tile/frame detections no longer depend on an object ID remaining stable after `dataclasses.replace`.
- Built Shapely polygons once and used STRtree candidates for ordinary OBB deduplication, cross-tile deduplication and orthomosaic-vs-raw map fusion. IoU now uses `intersection / (area_a + area_b - intersection)` without constructing a union geometry for each pair.
- Invalid or zero-area tile polygons are skipped with a warning rather than aborting a full orthomosaic.
- Removed ONNX per-vertex boundary clamping so the shared tile-edge rejection sees the original restored coordinates.
- Fixed PyTorch RGBA channel conversion and passed the configured `rect` option through to Ultralytics.
- Vectorized ONNX end-to-end candidate filtering before Python OBB decoding.
- Added a bounded dynamic ONNX batch limit and fixed/sidecar `max_det` checks; cached input/output metadata at session load.
- Corrected edge-inclusive geometry bounds in annotated image export. Stored OBB coordinates may touch `width`/`height`; Pillow drawing coordinates are clamped only at render time.
- Added `partial_error` with processed/failed tile counts when a scan returns detections but some tiles fail.
- Tile and raw-image fallback loops now check cancellation, preserve the root batch exception in logs and stop retrying on fatal provider errors or repeated failures.

### 2. API, workers and polling

- Defined the persistent `run_id` before image-detection ZIP registration.
- Corrected virtual-merge cleanup to call `list_project_records(project_id, "jobs")`.
- Added lightweight SQLite job-status reads that do not deserialize full inference results or rehydrate every detection during polling.
- Detection and training UIs now poll job status and fetch full results once after completion; transient polling interruptions retry with bounded backoff.
- Training start now returns HTTP 202 with a persistent job ID; the UI follows the job by polling rather than holding a training POST open for the full run.
- Added a retained-worker liveness reaper after API restart and removed the stale parent-process detection-job cache.
- Reviewed-image ZIP rebuild now runs in a background thread. The HTTP POST returns a task ID immediately, and a lightweight status endpoint exposes completion/failure. The browser downloads the updated archive only after completion.

### 3. Throughput and memory

- Orthomosaic tiles are read/prepared by a single producer into a one-batch bounded queue while the main thread performs inference.
- Raster display stretch uses bounded spatial samples instead of a full 1024×1024 resample of the entire large raster at startup.
- Standard RGB images are not fully loaded up front or needlessly converted through RGBA; alpha is read only where present.
- Raw-image cancellation no longer blocks in a `ThreadPoolExecutor` context-manager shutdown. The next batch is sized after adaptive OOM backoff is applied.
- PyProj CRS/Transformer objects are cached. `polygon_area_m2` supports projected foot-based CRSs by applying axis conversion factors.
- Diagnostic-only `pycolmap.incremental_mapping()` is disabled in the normal registration hot path unless `THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS=1` is explicitly set.
- LightGlue/ALIKED models are moved off CUDA and evicted when an orthomosaic registrar closes.
- Detect & Review renders 100 rows per page rather than rebuilding thousands of rows at once.

### 4. Source-data safety and diagnostics

- Dataset Scan & Prepare no longer deletes images, rewrites labels or edits the user's source `train`/`val` image lists. Invalid OBB labels are reported by validation instead.
- Production-path failures involving raster overview sampling, progress callbacks, worker cleanup, settings recovery, export metadata/cleanup and selected persisted-path resolution now emit structured warnings/debug logs instead of silently disappearing.
- Removed the unreachable PNG annotation export branch; annotated output remains JPEG.

## Deliberately preserved / not resolved in this increment

- The inference subprocess still bootstraps the current FastAPI application before invoking its persisted-job handler. Extracting a fully headless worker runtime requires a separate architecture refactor across closure-bound API dependencies; it is not claimed complete here.
- The 41-class YOLO26-OBB contract and 3-channel RGB inference contract remain intentional for the current model. Dynamic multi-modal RGB/reflectance/thermal channel contracts are future work.
- The pinned `ultralytics==8.4.231` compatibility gate remains strict to protect the trained/exported model contract.
- The Regression Analysis Report items (review dirty-state, reviewed ZIP trigger UX, raw-to-ortho clipped polygon persistence, CSV module columns, Windows OneDrive reparse-tag classification and old test expectations) are reserved for the next audit pass.
- Photogrammetry calibration/projection for PIX4Dmapper, PIX4Dmatic and Metashape remains deferred.

## Restrictions

- No tests were run or modified.
- The `tests/` directory was preserved unchanged.
- Testing Data was not accessed or modified.
- No CUDA/DirectML hardware run or Windows clean-machine installation was performed.
