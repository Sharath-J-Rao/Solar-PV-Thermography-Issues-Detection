# Engineering audit snapshot — v2.1.10.44

## Included remediation groups
1. Raster display parity, alpha/nodata masks and explicit array layout.
2. OBB elongated-shape and intra-tile deduplication guardrails.
3. ONNX non-uint8 input rejection and per-tile class-map cache removal.
4. Cancellation propagation and persistent-worker lifecycle protections.
5. Evidence sidecar durability through backup, restore and retention.
6. Optional hosted-mode authentication/path jail while retaining desktop default.
7. Hard-negative crop normalization, distinct-frame consensus provenance and optional thermal contrast profile.
8. Technology-bound, severity-free PDF reviewer guidance.

## Open / partial
- Full inference pipeline extraction from FastAPI `create_app()` is incomplete.
- Cloud mode lacks a fully certified container/object-store/chunked upload production stack.
- Multi-band RGB/reflectance model tensor architecture is not implemented; 3-channel uint8 remains the production detector contract.
- Codebase modularization of large API/UI/store files remains incomplete.
- GeoTIFF prefetch parallelism and annotation dataset-export handle reuse need further profiling/implementation.
- Negative-sample directory count caching and persistent review-export indexing need follow-up.
- Windows process acceptance and actual CUDA hardware parity remain unverified.
- Calibrated PIX4Dmapper/PIX4Dmatic/Metashape ray–DSM projection remains deferred.
- MCP Co-Pilot and AI-controlled training remain planned.
- TensorRT remains optional/deferred.

## Scope notes
- Keep strict internal tile-edge rejection; do not clamp partially clipped detections.
- Keep severity scoring/Delta-T automation out of field guidance.
- Thin-film hotspot-like inference-only PID remapping remains on hold.
- Do not mix Poly and Thin-film training examples or augmentation partners.
- Never claim production certification from archive integrity alone.
