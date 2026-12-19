# Implementation log — v2.1.10.72

- Moved the 775-line training execution body out of `thermoai/api.py` into `thermoai/training_job_runner.py` with explicit dependency injection.
- Simplified the API route to request preflight and dispatch into the shared runner.
- Added direct worker composition in `thermoai/training_worker_runtime.py`; the training child no longer creates a headless API app.
- Added validation for worker database path confinement and non-linked path components, including a post-directory-creation recheck.
- Updated CUDA worker auto-selection to respect process CPU limits/affinity; added focused regression tests for quota, affinity, platform caps and manual overrides.
- Measured direct worker composition in three fresh processes and recorded the comparison in the resource benchmark report.
- Updated active release markers and training performance documentation.
