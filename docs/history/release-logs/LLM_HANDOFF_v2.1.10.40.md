# SolarPV LLM engineering handoff — v2.1.10.40

## Start here

Read `README.md`, `STATUS.md`, `AUDIT_v2.1.10.40.md`, `IMPLEMENTATION_LOG_v2.1.10.40.md`, `VALIDATION_v2.1.10.40.md`, this handoff, and `reference/defects-and-remediations.pdf`. Verify the current source and tests before making changes.

## Requirements to preserve

- Work in small batches of three related implementations where practical. Package and verify a ZIP after each batch.
- Update focused tests with each change; run the full test suite at `.40`, `.45`, `.50`, etc.
- Keep TensorRT optional/deferred; do not install it by default.
- Keep Poly and Thin-film training physically separated and prevent cross-technology Mosaic/MixUp/CutMix.
- Thin-film hotspot-like inference-only remapping to PID class ID 7 remains explicitly on hold. Do not change training labels.
- Mixed-site inference has no technology-specific exclusions and displays the detection variability warning.
- GSD is advisory; never rescale source imagery or alter physical geometry to force a match.
- Do not access user Testing Data without an explicitly supplied path and authorization.

## Delivered through `.40`

- `.39`: server-side Detect & Review pagination, compact completed job results with indexed SQLite detection storage, compressed raw-frame evidence sidecars with inline fallback, native-pixel XYZ tiles and the tiled review viewer.
- `.40`: read-only PDF-derived defect guidance registry, validated `/api/v1/defect-guidance` endpoint and reviewer panel tied to the inference run's selected module technology.
- The supplied `reference/defects-and-remediations.pdf` is included in the release archive.

## PDF guidance safeguards

- Guidance is advisory only; it must not auto-diagnose causes or change model classes/confidence/geometry/training labels.
- The thin-film `>40 °C` threshold is displayed only as a reference note and must require a confirmed radiometric Celsius measurement before any future automated use.
- Do not turn the PDF's possible loss percentages into automatic production estimates.
- Cell-hot subcategories are optional field descriptors, not detector classes.

## Active implementation backlog

1. Fully extract inference service construction/execution from `thermoai/api.py`.
2. Add native Windows process acceptance for cancellation, crash/restart, duplicate dispatch, stale identity and shutdown.
3. Implement pose-weighted Geo-NMS only with trustworthy camera pose/angle and frame-centre metadata.
4. Add distinct-frame multi-view consensus with source-frame provenance and conservative thresholds.
5. Add hard-negative mining from verified excluded false positives.
6. Add optional thermal contrast normalization shared between Make Dataset and inference.
7. Continue API/UI/store modularization and Ruff/mypy CI gates; validate optional CUDA installation/provider parity on supported hardware.
8. MCP Co-Pilot with human-approved, reversible suggestions.
9. AI-controlled training with guarded configuration, evaluation, model versioning and approval-gated deployment/rollback.
10. Backup, restore and retention lifecycle for raw-frame evidence sidecars.

## Separately tracked / deferred

- PIX4Dmapper, PIX4Dmatic and Agisoft Metashape calibrated metadata ingestion and ray–DSM projection.
- TensorRT (optional only), RGB/reflectance/DSM model architecture and external platform connector.
- Thin-film hotspot-like inference-only remapping to class ID 7 (PID) remains on hold.

## Validation and limitations

- Full pytest: 215 passed, 3 skipped, 88 warnings.
- Three skipped tests require optional Ultralytics.
- Browser JS syntax and Python compile checks passed.
- Native Windows, CUDA hardware parity, large production site throughput and real-site accuracy are not certified.
