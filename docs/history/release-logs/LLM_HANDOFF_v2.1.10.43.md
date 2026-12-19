# SolarPV LLM engineering handoff — v2.1.10.43

## Start here

Read `README.md`, `STATUS.md`, `AUDIT_v2.1.10.43.md`, `IMPLEMENTATION_LOG_v2.1.10.43.md`, `VALIDATION_v2.1.10.43.md`, this handoff, and `reference/defects-and-remediations.pdf`. Verify source and tests before further edits.

## Preserve these requirements

- Work in batches of three related implementations; update focused tests with each change and package/verify after each batch.
- Save every release ZIP and checksum to ChatGPT Library under `/SolarPV/Releases/` as well as providing the download link.
- Run the complete pytest suite every five minor versions: `.40`, `.45`, `.50`, etc.
- Keep TensorRT optional/deferred; never install it by default.
- Keep Poly and Thin-film training datasets separate; no cross-technology Mosaic/MixUp/CutMix.
- Thin-film hotspot-like inference-only remapping to PID class ID 7 remains on hold. Do not change training annotations.
- Mixed-site inference has no technology-specific class exclusions and displays the detection-variability warning.
- PDF guidance remains advisory, read-only, and tied to the module technology captured for the inference run.
- GSD and camera view weighting are advisory; never alter source pixels or map geometry to force agreement.
- Do not access user Testing Data without an explicitly supplied path and authorization.

## Delivered through `.43`

- `.39`: paginated Detect & Review, compact job result storage, raw evidence sidecars with inline fallback, native-pixel XYZ viewer and editable source-coordinate OBB overlays.
- `.40`: PDF-derived field guidance registry, validated API and inference-run-bound reviewer guidance panel.
- `.43`: independent persisted-job dispatch boundary, duplicate worker command guard, and optional Geo-NMS view weighting from explicit off-nadir metadata.

## Active implementation backlog

1. Complete extraction of the inference pipeline/service construction and runtime dependencies out of `thermoai/api.py`.
2. Native Windows process acceptance for cancellation, child termination, restart, stale identity, duplicate launch and shutdown.
3. Distinct-frame multi-view consensus with source-frame provenance and conservative thresholds.
4. Hard-negative mining from verified excluded false positives.
5. Shared optional thermal contrast normalization between Make Dataset and inference.
6. API/UI/store modularization, Ruff/mypy CI gates and optional CUDA provider parity validation on supported hardware.
7. MCP Co-Pilot with human-reviewed suggestions, audit records and reversible actions.
8. AI-controlled training with locked dataset lineage, validation, model versioning and approval-gated deployment/rollback.
9. Backup, restore and retention lifecycle for compressed raw-frame evidence sidecars.

## Separately tracked / deferred

- PIX4Dmapper, PIX4Dmatic and Agisoft Metashape calibrated metadata ingestion plus ray–DSM projection.
- TensorRT (optional only), RGB/reflectance/DSM model architecture and external platform connector.
- Thin-film hotspot-like inference-only mapping to class ID 7 (PID) remains on hold.

## Validation status

- `.43` focused regression tests: 74 passed.
- Python compileall: passed.
- Full pytest checkpoint due at `.45`.
- Native Windows, CUDA hardware parity, large-site throughput and real-site accuracy remain unverified.
