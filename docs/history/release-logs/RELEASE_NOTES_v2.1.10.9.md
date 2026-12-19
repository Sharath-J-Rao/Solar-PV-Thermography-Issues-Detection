# Release notes — v2.1.10.9

## Workstream D — isolated inference worker and safe cancellation

- Detect & Review now launches inference in a dedicated child process using the existing inference pipeline and adapters. `.pt` and `.onnx` remain on the same inference path and share the same 41-class taxonomy.
- Inference request, run, lifecycle, progress, result and error remain persisted in SQLite. The API polling route always reads the persistent record so child-process updates are visible without stale parent-process snapshots.
- The API records worker PID/type and per-job log path. Restart recovery preserves a live inference child process and marks dead/orphaned workers interrupted. A parent supervisor records unexpected child exits while the API remains running.
- Detect & Review exposes a safe-cancel control. The API creates a per-job cancellation marker; the pipeline checks it at progress, tile and raw-image batch boundaries. It does not force-kill a process during a GPU kernel.
- Training and inference now reserve the single accelerator slot atomically in SQLite. ONNX export checks the persistent training/inference job state before competing for the accelerator.
- Existing training worker and safe cancellation, reviewed-missed-issue integration, Negative Samples, 1024×1024 orthomosaic profile options, ONNX Runtime adapter and Option 2 raw-image-primary/gap-fill behavior are retained.

## Verification boundary

- This rebuild is based on the recoverable v2.1.10.8 source archive, not on unavailable v2.1.10.9 source files.
- Python compilation and embedded UI JavaScript syntax checks are required for this archive. Custom SQLite reservation/recovery and cancellation-boundary smoke checks are run for this release.
- Existing test files are not modified. The full existing test suite and target Windows/GPU inference run are not claimed.
- A real successful Windows/GPU inference run, GPU resource reclamation under driver failure, and long-duration process supervision remain field acceptance items.
