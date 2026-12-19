# Implementation log — v2.1.10.65

## P1: isolated training worker context and cleanup boundary

### Gap addressed

The training child resolved the supplied context path before validation, which could erase evidence that the original path was a link. The parsed context also allowed arbitrary cancellation/pause paths, while worker cleanup removes those paths after execution. A modified context could therefore cause cleanup to unlink an unrelated path.

### Implemented

- Read the context via `open_regular_file_verified`, which checks regular-file type, link/reparse state and descriptor identity.
- Enforce a 1 MiB maximum context size before JSON decoding.
- Bind the context file to `<app_home>/cache/training_workers/<job_id>.json`.
- Bind cancel and pause markers to `<app_home>/cache/training_workers/<job_id>.cancel` and `.pause` respectively.
- Reject linked/reparse path components under the selected application home.
- Preserve the unresolved original `--context` path until these checks run; do not call `resolve()` before the safety check.

### Validation

- `python -m compileall -q thermoai run_training_worker.py`: passed.
- Existing focused regressions `tests/test_training_worker_service.py`, `tests/test_worker_control.py`, and `tests/test_training_control.py`: 18 passed.
- Manual canonical context: accepted.
- Manual modified cancel target: rejected.
- Manual symlink context: rejected.
- No `tests/` files were changed.

### Not certified

Windows junction/reparse-point execution and Windows installer/worker lifecycle remain to be run on a Windows target. The training executor is still injected through API composition; architectural extraction is not complete.
