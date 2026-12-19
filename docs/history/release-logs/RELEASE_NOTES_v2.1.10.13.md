# Release notes — v2.1.10.13

## Production persistence and lineage

- Schema v5 introduces explicit run-to-dataset lineage and durable job lifecycle/progress events.
- Existing training lineage is backfilled from registered model versions; existing jobs receive migration snapshot events.
- Inference result persistence is now idempotent and no longer deletes/recreates existing detections on each persistence call.
- Reviewer decisions and non-empty reviewer notes are preserved across inference result persistence. Detection IDs cannot be silently reassigned across inference runs.
- Detection persistence validates the canonical 41-class model index, confidence range and finite four-corner OBB geometry and retains spatial/registration provenance.
- Persistent API endpoints expose job events, run lineage, run datasets and stored detections.

## Carried forward

Worker process-start identity, operational JSON logging, privacy-filtered support bundles and guarded database/settings backup/restore from v2.1.10.12 are retained.

## Compatibility and product invariants

- The canonical 41-class taxonomy and model indices 0–40 remain unchanged.
- Severity is not reintroduced into the database, UI or exports.
- Raw-image detections remain primary in Option 2; orthomosaic detections remain gap-fill only.
- Existing `.pt` inference/training paths, ONNX adapter, three inference modes, existing Draw Box/annotation exporter and localization fallback chain are retained.

## Validation limits

The automated test suite was not run or modified for this increment. See `VALIDATION_v2.1.10.13.md`. Windows clean-machine, real GPU/YOLO, ONNX parity, vendor radiometry and field/site accuracy remain separate acceptance gates.
