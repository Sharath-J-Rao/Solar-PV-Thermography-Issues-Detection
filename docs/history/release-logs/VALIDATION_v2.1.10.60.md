# Validation — v2.1.10.60

## Passed

- Python syntax/bytecode compilation for `thermoai`, `tests`, `run_api.py`, `run_training_worker.py`, and `install_torch.py`.
- Embedded UI JavaScript syntax check using Node.js `--check`.
- Focused new-feature regression group: 25 passed, 2 skipped.
- Broad regression run: pytest printed 337 passed, 5 skipped, 1 deselected (the streaming test); the streaming test then passed independently (1 passed).
- Chat persistence verifies SQLite migration 12, bounded retention, 90-day expiry on restore, restoration after store reopen, and server-side history continuation across API calls.
- Cooperative training-control tests verify pause/resume, cancellation during pause, no-pause fast path, and rejection of linked pause signals.
- Live-metrics tests verify atomic snapshots, numeric sanitization, malformed-value handling, and API/UI integration paths.

## Skipped or unavailable

- MCP protocol integration tests: skipped because optional `mcp` SDK is not installed in the build environment.
- Ultralytics-specific tests: skipped because `ultralytics` is not installed in the build environment.
- Windows installers, persistent target Windows venv, external MCP host handshake, CUDA/GPU live training, and large real-site tests were not executable in this Linux environment.

## Incomplete qualification

The broad pytest invocation emitted its test summary, but the enclosing command wrapper did not return a clean exit code before timeout. Therefore, the release records the test outcomes but does not claim a clean full-suite process exit. Re-run `python -m pytest -q` on the target development environment before production acceptance.
