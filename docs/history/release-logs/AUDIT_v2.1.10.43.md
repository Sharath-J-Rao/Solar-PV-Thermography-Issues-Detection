# Engineering audit — v2.1.10.43

## Addressed in this increment

- Persisted inference job validation/dispatch now has a framework-independent service boundary.
- Duplicate job IDs are refused by a live persistent worker process.
- Geo-NMS can use explicit off-nadir metadata and a raw-frame centre penalty when trustworthy values are present.

## Partially addressed / still open

- The headless worker still obtains the larger pipeline closure from API-owned application construction. `_run_detection_job`, settings/model cache dependencies and other execution helpers still need extraction into independently constructed services.
- Portable tests cover worker dispatch, replacement and identity handling, but actual Windows process semantics, cancellation timing, crash recovery and repeated launch/shutdown require native Windows acceptance.
- Geo-NMS weighting is wired only for an explicit off-nadir field. Camera metadata exports that provide only pitch/yaw do not receive weighting; this is intentional to avoid convention errors.

## Not yet implemented

- Distinct-frame multi-view consensus.
- Verified false-positive hard-negative export workflow.
- Shared, opt-in thermal contrast profile for dataset generation and inference.
- Sidecar backup/restore/retention integration.
- Further API/UI/store modularization and Ruff/mypy CI enforcement.
- MCP Co-Pilot and approval-gated AI training.
- Calibrated PIX4D/Metashape ray–DSM projection is separately tracked/deferred.

## Validation evidence

- Focused regression run: 74 passed, 26 warnings.
- Python compileall passed.
- The `.45` full-suite checkpoint has not yet been run.
- Windows, GPU and real-site production acceptance are not claimed.
