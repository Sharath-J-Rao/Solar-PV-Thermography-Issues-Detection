# Implementation log — v2.1.10.36

## 1. Make Dataset disk-space preflight (`thermoai/dataset_builder.py`)

- Estimates candidate output tiles before any raster PNG tile is written.
- Uses RGB uint8 tile dimensions plus 64 KiB per tile and 10 MiB metadata overhead as a conservative estimate. Candidate tiles that intersect partial issue polygons are excluded because they are not written as labelled training tiles.
- Checks `SOLARPV_MAKE_DATASET_DISK_RESERVE_BYTES` (default 512 MiB) through the shared storage guard. Invalid reserve configuration falls back to the safe default.
- Writes free/required/reserve bytes, candidate count and estimate components into `export_manifest.json`; returns the final promoted manifest path and the preflight summary to the caller.
- A failure leaves no staging dataset or partially published dataset folder. The transactional wrapper may leave the selected empty output parent directory.

## 2. Persistent worker dispatch recovery (`thermoai/worker_control.py`, `thermoai/api.py`)

- On broken stdin/write/flush, the worker is removed from the reusable process cache before cleanup and an explicit dispatch error is raised.
- A subsequent valid job starts a new worker rather than reusing an unusable pipe.
- Process attach failure uses the controller's single discard path instead of duplicating close/terminate/kill logic in the API layer.
- Exited children have their stdin handles closed before replacement; supervisor identity checks only clear the matching current process, so a stale supervisor cannot clear a newer child.
- Graceful shutdown sends EOF and does not kill a healthy worker that may still be finishing an active job.

## 3. Regression tests

- Added Make Dataset low-space rejection and manifest estimate tests.
- Added worker broken-pipe cache reset, worker restart after unexpected exit, stale pipe close, process-identity-safe cleanup, warm process reuse and graceful shutdown tests.
- Updated the API attach-failure cleanup path.

## Test evidence

- Focused suite: 43 passed, 4 warnings across `test_worker_control.py`, `test_inference_worker_runtime.py`, `test_batch_dataset_creation.py`, `test_module_type_inference.py` and `test_inference.py`.
- Full suite is intentionally not run for this intermediate release; per user cadence, the next full-suite checkpoint is `.40`.
- Windows process acceptance and CUDA/GPU execution remain unverified in this Linux environment.
