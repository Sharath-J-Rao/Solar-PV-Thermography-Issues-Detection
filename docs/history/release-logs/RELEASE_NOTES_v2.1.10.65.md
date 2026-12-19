# SolarPV v2.1.10.65 — Training worker context boundary hardening

## Included

- Training workers now open context files through a verified regular-file/no-follow helper and enforce a 1 MiB context-size limit.
- The worker context path must match `<app_home>/cache/training_workers/<job_id>.json`.
- Cancellation and pause marker paths must match the same job's `<job_id>.cancel` and `<job_id>.pause` files in that directory; a modified context cannot redirect cleanup to an unrelated file.
- Existing linked/reparse path components in the training worker directory are rejected.
- The child entrypoint no longer resolves the `--context` path before validation, preserving the ability to detect a link/reparse point at the supplied path.
- The earlier v2.1.10.64 MCP transport and audit protections are retained.

## Validation

- `python -m compileall -q thermoai run_training_worker.py`: passed.
- Focused existing worker/service/control regressions: 18 passed.
- Manual valid-context test passed; modified cancellation path and symlink context were rejected.
- No test-suite files were modified. The broad suite was not run.

## Limitations

- Windows reparse-point behavior and installed Windows launch execution still require validation on Windows.
- The worker handler remains composed by the API module; this increment hardens its process boundary but does not complete API/worker architectural separation.
- RTX 4090 hardware performance and representative-site accuracy remain target-environment acceptance items.
