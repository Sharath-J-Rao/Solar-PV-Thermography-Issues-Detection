# SolarPV v2.1.10.71

## Major changes bundled in this increment

### 1. Inference execution and worker composition separation

- Moved domain inference-job execution into `thermoai/inference_job_runner.py`.
- Added direct, framework-independent composition in `thermoai/worker_runtime.py`.
- Persistent inference workers now construct their own SQLite store, settings reader, adapter cache, detector lock, runner and execution service without importing `thermoai.api`, FastAPI or Starlette.
- Preserved API validation/persistence/dispatch boundaries and persistent adapter reuse.

### 2. API request and accelerator reservation correctness

- Bound factory-local FastAPI `Request` annotations before route registration. This fixes restore, integration-status and streamed attachment endpoints being misclassified as query-parameter routes under postponed annotations.
- Training and inference job reservation now take a shared accelerator dispatch guard before the durable idle-slot transaction.
- ONNX export rechecks durable active jobs after acquiring its export/accelerator locks, closing the check-then-reserve race.
- Rejected training starts release the in-process training reservation even when failure happens before a job row/supervisor exists.

### 3. Hosted chunk-upload concurrency and release integrity

- Added a per-session OS file lock in addition to the process-local thread lock, serializing chunk writes and final assembly across API processes sharing one local filesystem.
- Re-read and revalidate the manifest after obtaining the lock so stale requests cannot act on a completed/removed session.
- Corrected `dataset_builder.py`, package metadata and Windows launcher/installer markers to the same active release version.
- Restored the hosted upload quota/resume documentation and updated the active roadmap.

## Included cumulative improvements from prior increments

Training telemetry throttling and CUDA-aware DataLoader worker defaults; resumable chunk status and staging quotas; persistent single-use Co-Pilot approvals with conversation binding; MCP transport hardening; worker context/path validation and cleanup; and framework-independent headless inference/model lifecycle.

## Validation

See `VALIDATION_v2.1.10.71.md`. RTX 4090, Windows target, MCP host and real-site validation are explicitly not claimed.
