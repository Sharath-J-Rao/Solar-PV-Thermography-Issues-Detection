# SolarPV v2.1.10.44 — raster correctness, recovery and hosted-mode patch

This is a source/packaging increment from v2.1.10.43. The test suite was neither run nor modified for this release, at the user's explicit request. Treat this build as **untested in this session**.

## Implemented source changes included in this patch

### Raster rendering and train/serve parity
- Annotation and dataset rendering use the shared asset-wide raster display profile instead of per-tile min/max stretching.
- Raster readers use explicit channel-first handling; GDAL dataset masks are intersected with validity masks for alpha/nodata-aware processing.
- Two-band thermal+alpha display inputs and higher-band display sources are handled without guessing layout from edge-tile dimensions.
- XYZ tile rendering uses the shared asset display range and a bounded thread-local raster handle cache instead of reopening the GeoTIFF for every tile request.
- Default new-install tile profile is aligned to 1024×1024; saved operator profiles are not silently overwritten.

### Detection correctness and inference safety
- Elongated OBB duplicate suppression uses intersection-over-smaller-area containment in addition to IoU, and same-tile one-to-one outputs receive a high-IoU safety pass.
- Strict internal tile-edge rejection remains in place; only outer-edge floating-point jitter receives a bounded tolerance.
- ONNX preprocessing rejects unnormalized non-uint8 inputs rather than silently clipping raw uint16/float32 data.
- `InferenceCancelled` is propagated as cancellation rather than converted into an inference/tile error.
- Class-map loading is cached by resolved path and file metadata; ONNX class validation is moved out of the per-tile decode path.
- Option-2 raw-frame consensus records unique source-frame provenance and only promotes candidates supported by the configured distinct-frame threshold; confidence is not inflated.
- Reviewer-confirmed excluded detections can be exported as technology-separated hard-negative crops with source provenance and a manifest.
- Optional thermal contrast profile selection is shared by Make Dataset and inference; the legacy percentile profile remains the default and raw radiometry/geometry is not changed.

### Evidence lifecycle and retention
- Compressed inference evidence is stored under project-owned evidence paths for new jobs; legacy cache references remain readable.
- Backup/restore carries referenced evidence sidecars, validates them before replacement, and includes evidence in rollback handling.
- Retention preserves referenced evidence and prunes only stale unreferenced app-owned sidecars.

### Deployment and runtime compatibility
- Optional hosted mode is isolated behind `SOLARPV_DEPLOY_MODE=hosted`; desktop remains the default.
- Hosted mode requires bearer-token authentication, a configured data root/path jail, allowed host validation, and hosted bind behavior without browser launch.
- Desktop startup retains its local loopback/browser workflow.
- Label-inspector backup bookkeeping is protected against concurrent mutation.
- Ultralytics runtime validation uses a compatible version window and structural capability checks instead of exact patch-version equality.
- Health/readiness endpoints are available for deployment supervision.

### Review guidance
- PDF-derived defect notes are informational only, tied to the module technology captured for the inference run, and traceable to source pages.
- Severity scoring and Delta-T-based severity automation are not included. Guidance does not change detector labels, confidence, review state, training targets or production-loss values.

## Reference material bundled
- `reference/defects-and-remediations.pdf` — field defect reference.
- `reference/SolarPV_v2.1.10.38_Production_Code_Audit_Blueprint.pdf` — nine-page codebase/architecture audit supplied by the user.

## Explicitly not claimed as complete
- Full extraction of the entire inference pipeline from `create_app()` is still in progress.
- Complete hosted cloud deployment (Docker topology, object storage/chunked upload and external production operations) is not certified.
- Native Windows, GPU/CUDA parity, large-site stress and real-site acceptance were not performed here.
- Full multi-band RGB/reflectance model tensors remain future architecture work; current detector contract remains 3-channel uint8.
- TensorRT remains optional/deferred.
- PIX4Dmapper/PIX4Dmatic/Metashape calibrated ray–DSM projection remains separately tracked for the post-core-production phase.
- MCP Co-Pilot and AI-controlled training remain planned, not completed.
- Thin-film hotspot-like inference-only remapping to class ID 7 (PID) remains on hold.

## Test policy for this release
- No pytest command was run.
- No file under `tests/` was modified for this patch release.
- The last known historical full-suite checkpoint was v2.1.10.40; it is not evidence that v2.1.10.44 passes tests.
