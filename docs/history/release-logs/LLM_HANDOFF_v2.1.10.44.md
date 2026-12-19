# SolarPV LLM handoff — v2.1.10.44

## Start here
Read `README.md`, `STATUS.md`, `AUDIT_v2.1.10.44.md`, `IMPLEMENTATION_LOG_v2.1.10.44.md`, `VALIDATION_v2.1.10.44.md`, `RELEASE_NOTES_v2.1.10.44.md`, and both PDFs in `reference/`.

## User constraints
- Do not run or modify the test suite unless the user explicitly authorizes it.
- Publish every release ZIP and checksum in ChatGPT Library at `/SolarPV/Releases/`, and provide a verified direct download link.
- Work in batches of three related implementations, publish the patch, then continue.
- Keep TensorRT optional; never add it to default install requirements.
- Poly and Thin-film datasets stay physically separate; augmentation must not cross technologies.
- Mixed-site inference is supported without technology-specific filtering and must show the detection-variability warning.
- Thin-film hotspot-like inference-only mapping to class ID 7 (PID) is on hold. Do not change training labels.
- Field guidance is read-only and severity-free. Do not add severity scoring or Delta-T-based severity automation.
- PIX4Dmapper, PIX4Dmatic and Agisoft Metashape calibrated projection is a separate planned item to implement after core production work; it requires metadata ingestion and calibrated ray–DSM intersection.
- MCP Co-Pilot and AI-controlled training are separate future implementation items.
- Do not access user Testing Data without explicit authorization and a supplied path.

## Delivered/source features through this increment
- `.39`: paginated Detect & Review, compact job result storage, evidence sidecars, native XYZ viewer.
- `.40`: severity-free advisory defect guidance with technology context and page traceability.
- `.43`: inference dispatch boundary, duplicate worker dispatch guard, explicit off-nadir Geo-NMS.
- `.44`: train/serve display normalization, alpha-mask validity, 2-band display handling, elongated/same-tile OBB dedup, ONNX dtype guard, cancellation propagation, class-map caching, faster interactive asset metadata, cached native XYZ raster handles, evidence backup/restore/retention, Ultralytics capability/version guard, hosted-mode security/launcher, 1024×1024 default, hard-negative workflow, distinct-frame consensus and optional shared thermal contrast.

## Remaining priorities
1. Finish full inference runtime extraction; remove remaining API-owned state and `create_app()` construction from worker path.
2. Harden Windows native worker process identity, cancellation and lifecycle acceptance.
3. Finish performance work: bounded multi-reader GeoTIFF prefetch and raster handle reuse in dataset export.
4. Cache negative-sample counts and index review export IDs rather than repeated directory walks.
5. Finish cloud mode: Docker/compose, chunked GeoTIFF upload and object-store integration; keep optional and separately deployable.
6. Complete full API/UI/store modularization and CI lint/type gates.
7. Implement formal ModalityConfig and multi-channel model tensor pipeline only as a separately gated future model architecture.
8. Implement large-footprint cross-tile handling while preserving strict internal edge rejection.
9. Implement PIX4Dmapper/PIX4Dmatic/Metashape calibrated ray–DSM projection and metadata ingestion after core production work.
10. MCP Co-Pilot with human approval/audit/undo.
11. AI-controlled training with dataset lineage, evaluation, approval-gated model deployment and rollback.

## Validation status
No tests were run or modified for `.44`, by user instruction. ZIP CRC/SHA validation is not software test coverage. Do not claim `.44` has passed the test suite.
