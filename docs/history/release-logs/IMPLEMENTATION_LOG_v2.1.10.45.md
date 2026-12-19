# Implementation log — v2.1.10.45

## User constraints
- No test suite execution.
- No files under `tests/` modified.
- TensorRT remains optional; no TensorRT dependency was added.
- No severity scoring or severity automation.

## Source and deployment changes
1. Hosted Label Inspector path validation now rejects relative `root` values. Hosted dataset roots must be absolute and resolve inside `SOLARPV_DATA_ROOT`, closing the case where a relative root could resolve against the server working directory. Child image/label paths continue to resolve beneath the selected dataset root.
2. Annotation dataset export now renders tile images with a bounded pool of up to four worker threads. Each worker opens one independent reader and reuses it for its assigned tile chunk; no Rasterio/Pillow handle is shared between threads. This replaces one open/close cycle per exported tile.
3. Added a hosted Docker deployment baseline: non-root container, persistent `/data` volume, required bearer token and host allowlist, health check, and a Compose configuration. CPU inference extras are installed; CUDA/TensorRT remain separate optional profiles.
4. Added a separate static-quality CI job using Ruff critical lint rules and mypy on three typed leaf modules. The existing regression-test job and test files were not changed.
5. Corrected active version metadata to v2.1.10.45 and documented verified source status versus external acceptance requirements.

## Existing roadmap items confirmed in source
- Server-side detection pagination and compact summary endpoints are wired to Detect & Review.
- Database-backed detections and compressed evidence sidecars are present.
- Native-pixel XYZ raster tile endpoint and browser viewer are present.
- `InferenceExecutionService` is extracted and wired; the runtime still uses the API module's lightweight headless host to assemble dependencies, so full service extraction remains partial.
- Persistent worker channel includes duplicate-dispatch protection, process restart handling and graceful shutdown; Windows acceptance remains unverified.
- Explicit off-nadir pose weighting is used by Geo-NMS when supported metadata exists.
- Distinct-frame consensus and reviewer-confirmed hard-negative export are present.
- Shared optional thermal contrast profiles are present, with legacy percentile scaling as default.
- Negative-sample image counts use a TTL cache; reviewed-miss export manifests use a one-time legacy import into SQLite.
- Outer-orthomosaic edge float-jitter tolerance is present in `_map_tile_detection_to_parent`; internal tile seams remain strict.
- ONNX decoder receives the one-time `class_map_validated` flag from the adapter.

## Still open / not certified
- The inference tiler still uses one bounded producer queue; a multi-reader inference prefetch pool is not implemented. Annotation export now has bounded parallel reader reuse.
- Full API/UI/store decomposition remains open despite the separate inference-service boundary.
- The training worker still constructs the API module's runtime host to reuse the training executor.
- Multi-band model input tensors (`ModalityConfig`, `ch`, reflectance/DSM channels, WarpedVRT-backed training/inference) are not implemented; detector remains 3-channel.
- Windows process lifecycle acceptance, NVIDIA CUDA numerical parity, real-site accuracy/performance and large-site stress remain external validation tasks.
- PIX4Dmapper/PIX4Dmatic/Metashape calibrated ray–DSM projection remains deferred.
- MCP Co-Pilot and AI-controlled training remain planned.
- TensorRT remains optional/deferred.

## Validation policy
No pytest command was run. No test file was changed. Only source inspection and release-archive integrity/checksum checks are permitted until the user authorizes test execution.
