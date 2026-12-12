# SolarPV status — v2.1.10.46

Current source/package increment: **2.1.10.46**.

This patch consolidates bounded inference raster reading and raster rendering after the `.45` baseline. It also records the duplication audit and post-implementation regression-test changes. **Pytest was not run.**

## Confirmed source features
- Recursive Make Dataset and Poly/Thin-film separation rules.
- Persistent inference worker channel, duplicate-job protection and restart safeguards.
- Server-side Detect & Review pagination, compact job summaries and SQLite detections.
- Native XYZ orthomosaic viewer and cached raster handles.
- Shared raster display profile, GDAL alpha masks and palette renderer.
- Bounded parallel annotation and inference readers.
- GSD tracking/warnings, stage telemetry and SSE job progress.
- Pose-metadata gated Geo-NMS, distinct-frame consensus and reviewer-confirmed hard-negative export.
- Evidence sidecar backup/restore/retention.
- Optional COG conversion, chunked hosted TIFF upload, hosted path/auth checks and Docker/Compose baseline.
- Severity-free field-reference guidance.

## Partial/open
- Full independent worker service extraction.
- Full API/store modularization.
- Multi-service hosted topology, durable queue/shared object storage, OIDC/JWT tenant identity, S3/GCS and Postgres/PostGIS.
- Windows, CUDA, and real-site production acceptance.

## Deferred
- TensorRT remains optional.
- Multi-band RGB/reflectance model input remains deferred; current model is 3-channel uint8.
- PIX4Dmapper/PIX4Dmatic/Metashape calibrated ray–DSM projection.
- MCP Co-Pilot and AI-controlled training as separate future items.
- Thin-film hotspot-to-PID inference-only remapping remains on hold.

See `LLM_HANDOFF_v2.1.10.46.md` for the next work sequence.
