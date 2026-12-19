# Engineering audit — v2.1.10.37

## Addressed in this increment

1. Added bounded keyset pagination for detections by run. The additive API endpoint returns an item page, total count, limit and opaque next cursor. A composite `(run_id, created_at, id)` index supports deterministic page ordering. Existing unpaged detection endpoints remain available for backward compatibility.
2. Added native GSD measurement helpers. Projected CRS axes are converted to metres; geographic CRS pixel vectors are measured geodesically at the raster centre. Unknown, invalid or unsupported measurements remain unavailable rather than being guessed.
3. Make Dataset writes the measured native GSD to `data.yaml` as `solar_pv_gsd` and retains the existing orthomosaic GSD manifest entry.
4. Training source discovery reads verified GSD metadata and calculates the median training GSD across sources. The aggregate is included in the virtual dataset manifest, training run metadata and registered model-version metadata.
5. Inference estimates native input orthomosaic GSD and compares it with the registered model's training median. A warning is returned and shown in the UI only when both values are valid and the scale ratio exceeds `SOLARPV_GSD_SCALE_WARNING_FACTOR` (default 2.0). No imagery is resampled and no physical measurements are changed.
6. Added tests for pagination cursor stability/validation, schema index migration, geographic/projected GSD calculations, source GSD aggregation, metadata persistence and warning thresholds.

## Open findings

- Pagination is available as an additive API, but the existing review UI still consumes the full completed-job result. UI-side detection-page navigation and lightweight `jobs.result_json` remain to be implemented.
- Inference service execution remains housed in the `create_app` closure in `thermoai/api.py`; `worker_mode=True` avoids route/middleware construction but is not a complete service extraction.
- Native-resolution XYZ tiled orthomosaic viewing with editable vector OBB overlays remains open.
- Native Windows process acceptance, CUDA installer/ONNX numerical parity on supported NVIDIA hardware, and real-site performance/accuracy remain unverified.
- Pose-weighted geo-NMS must remain disabled when camera pose/angle or frame-centre metadata is missing or unreliable.
- Multi-view consensus needs distinct-frame provenance and conservative recall thresholds. Hard-negative export and shared thermal normalization remain open.
- API/UI/store modularization and Ruff/mypy CI gates remain open.

TensorRT, calibrated PIX4D/Metashape ray/DSM projection, RGB/reflectance modality, MCP/AI workflows and external platform connectors remain deferred. TensorRT remains optional and is not installed or enabled by default.
