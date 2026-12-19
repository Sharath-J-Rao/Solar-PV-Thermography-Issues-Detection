# Implementation log — v2.1.10.66

## P1: best-effort, app-home-confined worker cleanup

### Gap addressed

The training worker's `finally` block directly called `Path.unlink()` on cancellation, pause and context files. An exception while removing the first artifact could skip the remaining cleanup and mask the worker's outcome. The service also lacked a second containment check when invoked outside the normal validated CLI entrypoint.

### Implemented

- Added one cleanup helper that validates each candidate path beneath `app_home` using the shared path-boundary helper.
- Removes only regular non-linked files. Linked/reparse points and special files are retained rather than followed or deleted.
- Handles cleanup artifacts independently, so one unsafe/missing path does not stop cleanup of other owned files.
- Logs cleanup failure by category and exception type without echoing an absolute filesystem path.
- Cleanup errors are non-fatal and do not replace the worker's persisted terminal status or executor error.

### Validation

- `python -m compileall -q thermoai run_training_worker.py`: passed.
- Existing `tests/test_training_worker_service.py`, `tests/test_worker_control.py`, and `tests/test_training_control.py`: 18 passed.
- Manual out-of-app-home test: external file retained; valid context file removed; completed status preserved.
- Manual FIFO test: special file retained; worker returned success.
- No files under `tests/` were changed.

### Not certified

Windows junction/reparse-point execution, real worker shutdown/recovery on Windows, and GPU pause/resume/cancel behavior remain target-environment validation items.
