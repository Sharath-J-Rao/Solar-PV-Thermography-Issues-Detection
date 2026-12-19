# SolarPV v2.1.10.43 — Inference service boundary, worker idempotency and pose-aware Geo-NMS

## Implemented in this batch

1. Extracted persisted inference job validation/dispatch into `thermoai/inference_service.py`. It has no FastAPI imports and receives the store, request model, mode type, raw-frame path resolver and pipeline runner through dependency injection. The full pipeline still has dependencies created inside `create_app`; complete service extraction remains open.
2. Added per-worker duplicate job-ID protection to `PersistentWorkerChannel`. A live worker cannot receive the same persisted job ID twice. The set is reset when the child is replaced or discarded, allowing a fresh process to retry.
3. Added optional pose-aware Geo-NMS weighting. Explicit off-nadir metadata is read from supported named camera-position fields and XMP. Mapped detections receive `cos²(theta)` weighting and a 0.5 centre penalty when the raw-frame detection centre lies in the outer 10% image margin. No yaw/pitch guess is made.

## Compatibility and safety

- When off-nadir metadata is absent, ambiguous, non-finite or outside 0–90 degrees, deduplication preserves the existing confidence-only order.
- Camera pitch, yaw and PIX4D omega/phi/kappa are not silently interpreted as off-nadir angle.
- Detector class IDs, training labels, image pixels and geospatial coordinates are not altered by the weighting.
- Persistent inference remains serial; this change prevents duplicate command dispatch, not parallel execution.
- TensorRT remains optional/deferred.
- The supplied `reference/defects-and-remediations.pdf` is preserved in this release.

## Validation

- Combined focused worker, job identity, service boundary, registration, Geo-NMS, inference and API tests: 74 passed, 26 warnings.
- Additional explicit CSV/XMP off-nadir tests passed.
- `python -m compileall -q thermoai tests`: passed.
- Full-suite checkpoint remains `.45` per the requested five-minor cadence.
- Native Windows and NVIDIA hardware acceptance are not claimed.
