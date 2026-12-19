# SolarPV source audit — v2.1.10.46

## Scope
This snapshot records implementation state after the v2.1.10.45 baseline, the useful remediations from the v2.1.10.38 codebase audit, the duplication review, and the explicitly requested test-module updates. It is a source audit, not a production certification.

## Newly completed in .46
- Inference raster reading now uses a bounded 1–4 thread pool with a bounded prefetch queue (maximum four batches). Each reader thread owns and reuses its own Rasterio/Pillow context. Read results are restored to source tile order before inference; cancellation and producer failures stop publication and clean up reader contexts.
- Shared `raster_window_to_rgb()` centralizes palette expansion, alpha/validity masking and asset-wide contrast conversion for inference, preview, XYZ tiles and annotation overview rendering.
- `.dockerignore` excludes archived historical release logs from Docker build context while preserving them in release ZIPs.
- Historical release notes/logs from the previous root increment are kept in `docs/history/release-logs/` rather than cluttering the repository root.
- Added/updated regression cases for upload integrity, missing chunks, invalid GeoTIFFs, packaged static UI, bounded reader configuration, and palette/alpha display conversion.

## Confirmed source behavior carried forward
- Detect & Review pagination, database-backed detections and compact job summaries.
- Native-resolution, run-linked XYZ raster viewer and cached raster handles.
- GSD metadata propagation and advisory scale mismatch warning.
- Persistent inference worker with duplicate job-ID guard and restart handling.
- Explicit-off-nadir metadata-gated Geo-NMS; missing/ambiguous geometry falls back to legacy ordering.
- Distinct-frame consensus, reviewer-approved hard-negative export and shared thermal contrast profiles.
- Outer-edge float jitter tolerance is applied only at true orthomosaic boundaries; internal tile-edge rejection remains strict.
- Annotation/inference share global display normalization and GDAL dataset masks; ONNX rejects unnormalized non-uint8 arrays; cancellation exceptions propagate.
- Class-map loading is cached and ONNX validates class names at adapter load.
- Hosted request auth/host allowlist/data-root checks; Label Inspector has an additional router-level data-root guard.
- Chunked GeoTIFF upload validates chunks, total digest and raster readability before publication; optional COG conversion is opt-in.
- Docker/Compose hosted baseline, operational health/readiness and request metrics are present.

## Partial / not completed
- The inference and training child processes have headless boundaries, but execution closures and dependency initialization still originate in `thermoai.api`; full framework-independent service extraction is incomplete.
- API route extraction has started (`routes/operations.py`, `routes/detection_review.py`, `routes/job_events.py`, `routes/chunked_uploads.py`), but the complete API/UI/store repository decomposition is incomplete. UI is a static packaged asset, but there are still inline scripts and endpoint contracts to modularize further.
- Docker Compose is a single hosted service, not the proposed independently scaled API/inference/training topology.
- Full hosted authentication is bearer-token based; identity-provider/JWT/OIDC integration, cloud object-storage credentials and tenant isolation are not included.

## Deferred by scope / architecture decision
- Full `ModalityConfig`, >3-channel model tensors, float reflectance training storage, and `WarpedVRT` RGB/thermal/reflectance fusion. Current detector contract remains 3-channel uint8; do not claim multispectral model support.
- Direct S3/GCS `/vsis3`/`/vsicurl` streaming and Postgres/PostGIS persistence.
- PIX4Dmapper/PIX4Dmatic/Agisoft Metashape calibrated ray–DSM projection and camera metadata ingestion; planned after core production work.
- MCP Co-Pilot and AI-controlled training; tracked as separate future projects.
- TensorRT remains optional and is not installed by default.
- Thin-film hotspot-like inference-only remapping to PID class ID 7 remains on hold.

## External validation still required
- Windows installation, worker cancellation/restart and OneDrive behavior.
- NVIDIA CUDA/ONNX numerical parity on supported physical hardware.
- Representative Poly, Thin-film and Mixed-site datasets; large-site memory, throughput, geospatial and export acceptance.
- Security review and deployment acceptance of hosted infrastructure.

## Test policy for this increment
Test-related changes were made only after the ten-item implementation batch and duplication audit, as requested. Pytest was **not run**. No test result or production certification is claimed by this document.
