# SolarPV v2.1.10.66 — Worker cleanup containment

## Included

- Training worker cleanup now validates each context/cancellation/pause artifact beneath the configured application home before attempting deletion.
- Only regular, non-linked files are removed; symlinks, reparse points, directories, FIFOs and other special files are retained.
- Cleanup is best-effort and independently applied to each artifact. A cleanup failure is logged without masking the worker executor exception or successful terminal job result.
- The context-file boundary protections from v2.1.10.65 and MCP transport protections from v2.1.10.64 are retained.

## Validation

- `python -m compileall -q thermoai run_training_worker.py`: passed.
- Existing focused worker/service/control regressions: 18 passed.
- Manual cleanup checks: out-of-application-home target retained; FIFO target retained; context file removed; completed job result remained successful.
- No test-suite files were modified. The broad suite was not run.

## Limitations

- Windows reparse-point and ACL behavior, Windows worker launch/shutdown, GPU lifecycle and production acceptance still require target-environment validation.
- Training and inference execution handlers remain partially coupled to API composition; full worker-service extraction is still pending.
