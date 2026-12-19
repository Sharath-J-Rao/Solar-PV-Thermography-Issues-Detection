# Implementation log — v2.1.10.43

## Step 1 — Extract persisted-job dispatch

- Added `InferenceExecutionService` in `thermoai/inference_service.py`.
- Moved database lookup, kind validation, request parsing, mode conversion, raw-frame resolution and pipeline invocation out of the nested API dispatch closure.
- The module has no FastAPI import; dependencies are injected.
- Added tests proving standalone dispatch, no-raw-folder handling and rejection of missing/non-inference jobs.
- Scope note: `_run_detection_job` and parts of its dependency graph are still constructed inside `create_app`; the overall inference service extraction is partially complete.

## Step 2 — Prevent duplicate dispatch

- `PersistentWorkerChannel` now records job IDs accepted by its current child process.
- Repeated dispatch of the same ID raises `WorkerDispatchError` before writing to the command pipe.
- The set is cleared when a worker exits, is discarded, is replaced or is stopped.
- Tests cover duplicate refusal and same-ID redispatch after process replacement.

## Step 3 — Pose-aware Geo-NMS

- Added explicit `off_nadir_angle_deg` to camera pose metadata.
- Read explicit off-nadir fields from named POS/CSV columns and XMP sidecars; preserve it during CRS projection.
- Added `pose_view_weight()` implementing `cos²(theta)` and a 0.5 outer-10%-margin penalty.
- Carries the ephemeral weight with mapped raw-frame detections and uses it to prioritize duplicate suppression.
- Missing/invalid pose angle preserves confidence-only ordering. Yaw/pitch are not treated as off-nadir.

## Tests

- Combined focused tests: 74 passed, 26 warnings.
- `python -m compileall -q thermoai tests`: passed.
- Full pytest not run at `.43`; the requested full-suite cadence is `.40`, `.45`, `.50`, etc.
