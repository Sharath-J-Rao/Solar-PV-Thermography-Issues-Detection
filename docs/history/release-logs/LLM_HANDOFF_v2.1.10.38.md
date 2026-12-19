# SolarPV LLM engineering handoff — v2.1.10.38

## Start here

Read `README.md`, `STATUS.md`, `AUDIT_v2.1.10.38.md`, `IMPLEMENTATION_LOG_v2.1.10.38.md`, `VALIDATION_v2.1.10.38.md`, this handoff and `reference/defects-and-remediations.pdf`. Verify prior findings against current source and tests before changing behavior.

## User requirements to preserve

- TensorRT remains optional/deferred. Do not add it to default dependencies or standard installers. CUDA ONNX Runtime is a separate optional profile.
- Thin-film and poly training folders stay physically separate. Technology is part of the augmentation group identity; Mosaic/MixUp/CutMix must not cross technologies.
- Thin-film and poly exclusion rules remain as recorded in earlier handoffs; do not change the global 41-class taxonomy. Mixed inference must apply no technology-specific exclusions and must display the detection-variability warning.
- Thin-film hotspot-like inference-only remapping to class ID 7 (PID) was discussed, then explicitly put on hold by the user. Do not implement it until re-authorized. Do not alter training labels/supervision masks for it.
- Recursive Make Dataset discovery pairs orthomosaic and issue GeoJSON in the same source folder; report ambiguities rather than guessing.
- Do not access user Testing Data without an explicitly supplied path and authorization.
- GSD is advisory only. Do not resample source pixels or silently alter map geometry/physical measurements to make GSD values match. Missing GSD stays unavailable, not guessed.

## Delivered through `.38`

- All `.37` functionality: persistent headless warm worker, bounded raw-frame registration, module-technology-aware training separation, Make Dataset recursive discovery, storage preflights, cleanup/retention, SSE, port-resilient startup, telemetry, optional CUDA profile, keyset detection API and GSD metadata/warnings.
- `.38`: filtered keyset detections API (asset path, model index, review status), per-run/per-asset detection facet counts, and compact inference job summary HTTP endpoint.
- Existing full job/detection APIs retained for backward compatibility.

## Active implementation backlog (12 priorities)

1. Migrate Detect & Review UI to page navigation and server-side filters, including dirty-edit preservation and page-aware keyboard navigation.
2. Store `jobs.result_json` as a genuinely lightweight summary; move raw image pixel evidence to a durable indexed evidence representation before dropping duplicate arrays.
3. Add native-resolution XYZ tiled orthomosaic viewer with editable vector OBB overlays.
4. Extract inference service construction/execution from `thermoai/api.py`; worker host should not call `create_app`.
5. Add native Windows process acceptance for crash/restart, cancellation, duplicate dispatch, stale process identity and shutdown.
6. Implement pose-weighted geo-NMS only with reliable camera pose/angle and frame-centre metadata.
7. Add distinct-frame multi-view consensus with provenance and conservative thresholds.
8. Add hard-negative mining export from verified excluded false positives.
9. Add optional thermal contrast normalization shared by dataset creation and inference.
10. Continue API/UI/store modularization and Ruff/mypy CI gates; validate CUDA installer/provider parity on supported hardware.
11. MCP Co-Pilot: safe AI-assisted false-positive audit, pattern review, missed-issue suggestions and reversible review actions with full audit trail.
12. AI-controlled training: guarded dataset preparation, configuration suggestions, training orchestration, evaluation, model versioning and approval-gated deployment/rollback.

## Test cadence

Update relevant tests with each code change and run focused regression modules for each batch. Run the complete pytest suite at `.40`, `.45`, `.50`, etc. `.38` focused result: 75 passed, 26 warnings; `python -m compileall -q thermoai tests` passed.

## Deferred

TensorRT integration, PIX4D/Metashape calibrated ray/DSM projection, RGB/reflectance/DSM model architecture, external platform connector and qualification work explicitly excluded by the user.
