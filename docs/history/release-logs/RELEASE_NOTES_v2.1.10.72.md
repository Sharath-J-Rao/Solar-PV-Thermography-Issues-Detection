# SolarPV v2.1.10.72

## Major changes bundled in this increment

### 1. Independent training execution runtime

- Extracted the training execution workflow into `thermoai/training_job_runner.py`.
- Added `thermoai/training_worker_runtime.py` to compose the child process directly from the job context, SQLite, settings, the worker host and the runner.
- `run_training_worker.py` no longer constructs `create_app()` or imports API route composition, FastAPI or Starlette.
- The API still owns HTTP request preflight, persistent job creation and process dispatch; the same execution runner is used for the API compatibility path.

### 2. Worker context and database boundary hardening

- Persisted training contexts now reject database paths outside the application home.
- Rejects linked/reparse-point application roots, database parents and database files before use.
- Revalidates the database parent after creating it and immediately before SQLite initialization.

### 3. Resource-aware CUDA DataLoader worker selection

- Auto worker selection now prefers process-visible CPU quota/affinity rather than host-wide `os.cpu_count()`.
- Uses roughly half the available process CPUs, bounded to 1–8, with a maximum of four on Windows.
- Manual `Workers` override remains exact when `AutoWorkers` is disabled; CPU-only runs retain their configured worker count.

## Validation

See `VALIDATION_v2.1.10.72.md`, `TRAINING_WORKER_RESOURCE_BENCHMARK_v2.1.10.72.md` and `EXPERT_AUDIT_v2.1.10.72.md`.

RTX 4090 epoch throughput/AMP accuracy, Windows process lifecycle and full-site defect precision/recall remain unverified here.
