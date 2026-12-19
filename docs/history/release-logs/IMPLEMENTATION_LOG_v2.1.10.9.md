# Implementation log — v2.1.10.9

## Protected baseline
- Rebuilt from the supplied/recoverable v2.1.10.8 archive.
- Kept the 41-class taxonomy, ONNX and PyTorch adapters, existing inference modes, raw-image-primary Option 2, and training-worker behavior.

## Workstream D implementation
- Added `thermoai.inference_worker` as a subprocess entry point. The child reloads the persisted request from SQLite and invokes the existing inference job function; model selection, batching, tiling, registration, post-processing and exports are not duplicated.
- Replaced the parent API's inference thread with a subprocess launch and a small process-supervision thread. The supervisor only waits for process exit; image inference runs only in the child.
- Added a transactional SQLite reservation method for inference and expanded the training reservation check so training and inference cannot both hold the application accelerator slot. ONNX export also checks persistent active training/inference records.
- Added worker PID/type/log metadata. Restart recovery retains live `training_process` and `inference_process` jobs and marks other active jobs interrupted.
- Added inference cancellation using the existing `/api/v1/jobs/{job_id}/cancel` endpoint and a per-job marker file. `InferencePipeline` checks cancellation at safe processing boundaries via `InferenceCancelled`; no forceful termination is used.
- Added Cancel detection controls to the Detect & Review UI.

## Important implementation boundary
- The cooperative cancellation signal is checked between tile/image batches and progress phases; an in-flight CUDA kernel or library call is allowed to return before cancellation is applied.
- PID liveness is a basic OS-level check; PID reuse and process identity hardening remain a production security consideration.
