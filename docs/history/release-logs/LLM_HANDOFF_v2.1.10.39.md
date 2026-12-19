# SolarPV LLM engineering handoff — v2.1.10.39

## Start here

Read `README.md`, `STATUS.md`, `AUDIT_v2.1.10.39.md`, `IMPLEMENTATION_LOG_v2.1.10.39.md`, `VALIDATION_v2.1.10.39.md`, this handoff and `reference/defects-and-remediations.pdf`. Verify prior findings against current source and tests before changing behavior.

## User requirements to preserve

- Implement in batches of three related items where practical. Package and verify a download ZIP after each batch before proceeding.
- Update relevant tests during implementation; run the complete pytest suite at `.40`, `.45`, `.50`, etc. Focused regression tests are expected for every batch.
- TensorRT remains optional/deferred. Do not add it to default dependencies or standard installers. CUDA ONNX Runtime is a separate optional profile.
- Thin-film and poly training folders stay physically separate. Technology is part of augmentation group identity; Mosaic/MixUp/CutMix must not cross technologies.
- Thin-film hotspot-like inference-only remapping to class ID 7 (PID) was discussed, then explicitly put on hold. Do not implement until re-authorized. Do not alter training labels/supervision masks for it.
- Mixed inference applies no technology-specific exclusions and displays the detection-variability warning.
- Recursive Make Dataset discovers orthomosaic and matching issue GeoJSON within the selected tree; report ambiguity instead of guessing.
- GSD is advisory only. Do not resample source pixels or silently alter map geometry/physical measurements to make GSD values match.
- Do not access user Testing Data without an explicitly supplied path and authorization.

## Delivered through `.39`

- `.37`/`.38`: run-scoped keyset detection API, class/status/asset filters, detection facet counts, compact summary endpoint and GSD tracking.
- `.39`: Detect & Review UI migrated to keyset page navigation/filtering, review actions refreshed from database state, and explicit review/GeoJSON exports fetch all pages in bounded chunks.
- `.39`: completed inference results compact map detections out of `jobs.result_json` after SQLite persistence; raw pixel-frame detections are atomically compressed to gzip sidecars with inline fallback and legacy full-job restoration.
- `.39`: run-linked native-pixel XYZ tile routes and native-resolution review dialog; overlays reflect current page and persisted OBB translation writes source-pixel geometry through the existing edit API.
- Existing legacy full-job and unpaged detection endpoints remain available for compatibility.
- The supplied reference PDF remains at `reference/defects-and-remediations.pdf`.

## Active implementation backlog

1. Fully extract inference service construction/execution from `thermoai/api.py`; the current headless worker host still shares the API module's execution closure.
2. Add native Windows process acceptance for cancellation, crash/restart, duplicate dispatch, stale process identity and shutdown.
3. Implement pose-weighted Geo-NMS only with trustworthy camera pose/angle and frame-centre metadata.
4. Add distinct-frame multi-view consensus with source-frame provenance and conservative promotion thresholds.
5. Add hard-negative mining from verified excluded false positives.
6. Add optional thermal contrast normalization shared between Make Dataset and inference.
7. Continue API/UI/store modularization and Ruff/mypy CI gates; validate optional CUDA install/provider parity on supported hardware.
8. MCP Co-Pilot: safe AI-assisted false-positive auditing, review explanations, missed-issue suggestions and reversible actions with explicit human approval.
9. AI-controlled training: guarded dataset preparation, configuration suggestions, training orchestration, evaluation, model versioning and approval-gated deployment/rollback.
10. Define backup, restore and retention lifecycle for compressed raw-frame evidence sidecars.

## Separately tracked / deferred

- PIX4Dmapper, PIX4Dmatic and Agisoft Metashape calibrated metadata ingestion and ray–DSM projection; implement after core production reliability work.
- TensorRT integration (optional only), RGB/reflectance/DSM model architecture and external platform connector.
- Production qualification exclusions remain as previously specified.

## Tests and known limits

- `.39` focused test run: 40 passed, 34 warnings.
- Python compileall and browser `node --check`: passed.
- Full pytest suite next at `.40`.
- No native Windows clean-machine acceptance, CUDA hardware parity, large production site benchmark or real-site accuracy certification is claimed.
- Native tiled viewing requires the optional `raster` and `image` extras. Current overlays are for the current page; the viewer supports translating persisted OBBs, while the main canvas retains class/resize edits.
- Sidecar backup/restore/retention is not yet complete; do not treat cache sidecars as a long-term archive until that work is closed.
