# SolarPV v2.1.10.45 — hosted path safety and bounded annotation export

This is an untested source increment from v2.1.10.44. Per explicit instruction, the test suite was not run or modified.

## New in .45
- Hosted Label Inspector roots must be absolute paths within `SOLARPV_DATA_ROOT`; relative roots are rejected to prevent resolution against the service working directory.
- Annotation dataset tile rendering uses up to four worker threads, each with its own reused raster/image reader. This reduces repeated file open/close overhead while bounding reader count and avoiding cross-thread handle sharing.
- Added a Dockerfile and Compose deployment baseline for opt-in hosted mode, with non-root execution, persistent data volume, bearer token, host allowlist, health check and TLS/reverse-proxy deployment guidance.
- Added a separate Ruff/mypy static-quality CI job scoped to three typed leaf modules. The regression-test workflow remains unchanged.

## Confirmed existing implementations
- Detect & Review uses server-side keyset pagination and filtered page requests; explicit exports traverse all pages.
- Compact job summaries and SQLite-backed detections are present; raw-frame evidence uses compressed sidecars with backup/restore/retention handling.
- Native-resolution orthomosaic viewing uses run-linked XYZ raster tiles and a browser canvas viewer.
- Pose-aware Geo-NMS, distinct-frame consensus, reviewer-confirmed hard-negative export and shared thermal contrast profiles are present.
- Negative-sample counts are TTL-cached; reviewed-miss export manifests use an SQLite index after a one-time legacy manifest import.
- Outer-edge subpixel tolerance is present only at the true outer orthomosaic perimeter; internal tile edges remain strict.
- ONNX class validation is performed on adapter load and the validated flag is passed to each decoder call.

## Still partial or pending
- Independent inference service extraction: the dispatch service is separated and wired, but the worker runtime still obtains dependencies through the API module's lightweight headless host.
- Windows worker lifecycle, CUDA/ONNX parity on NVIDIA hardware, and real-site performance/accuracy remain unverified external acceptance work.
- Inference raster tile reading still uses one producer thread and a bounded queue; the new four-worker pool applies to annotation dataset export.
- Full API/UI/store modularization remains pending; current modules are still large.
- Multi-band RGB/reflectance/DSM model tensors remain unimplemented; model input is still 3-channel.
- PIX4D/Metashape calibrated ray–DSM projection, MCP Co-Pilot and AI-controlled training remain planned/deferred.
- TensorRT remains optional and is not installed by this package.

## Production-readiness note
The source contains substantial production safeguards, but this release is not certified for unrestricted production. Native Windows acceptance, NVIDIA hardware parity, backups/restores under real storage conditions, long-duration worker operation, and representative site qualification are still required.

## Test policy
- No pytest command was run.
- No file under `tests/` was modified.
- The last historical full-suite checkpoint remains v2.1.10.40 and does not certify .45.
