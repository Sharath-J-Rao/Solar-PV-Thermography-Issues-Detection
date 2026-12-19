# Engineering audit — SolarPV v2.1.10.35

## Release assessment

Intermediate production-hardening increment. The full Python test suite passed in the current Linux container, but this is not Windows/GPU/real-site qualification.

## Newly implemented

1. Fail-closed managed retention for expired generated virtual-merge datasets and superseded reviewed ZIP exports.
2. Training dataset-preparation disk-space estimate for staged curated negative images before output creation.
3. Persistent inference-worker resource cleanup on graceful stop, EOF and command-stream failure.

## Carried forward

- Headless inference host, persistent warm worker, bounded frame registration.
- Module type filtering, recursive Make Dataset and technology-separated supervision groups.
- SSE job progress, port-resilient loopback startup, inference stage telemetry and export disk guard.
- Optional CUDA ONNX Runtime install profile; TensorRT remains deferred.

## Remaining priority work

### High

- Complete independent inference service extraction; worker closures still originate inside `thermoai/api.py` and are initialized by `create_app(worker_mode=True)`.
- Add process-level worker crash/restart tests, active-job cancellation behavior, stale identity handling and Windows shutdown acceptance.
- Validate optional CUDA installer and CPU/CUDA ONNX numerical parity on supported NVIDIA/Windows hardware.
- Extend storage estimates to raster tiling in Make Dataset, training archive/copy workflows and other large generated outputs.

### Medium

- Server-side paginated detection queries and lightweight job result summaries.
- Native-GSD XYZ tiled orthomosaic viewer.
- GSD-aware inference warnings/configuration.
- Geo-NMS weighting using only reliable camera pose/off-nadir and center-frame metadata.
- Distinct-frame multi-view consensus with provenance and conservative promotion thresholds.
- Hard-negative mining workflow for reviewed false positives.
- Optional consistent thermal contrast normalization used identically by dataset preparation and inference.
- API/UI/store module decomposition and Ruff/mypy/CI gates.

### Deferred

- TensorRT engine/provider/cache/installer (explicitly keep optional).
- Calibrated PIX4Dmapper/PIX4Dmatic/Metashape ray-to-DSM projection.
- RGB/reflectance/DSM modality bundle and model architecture changes.
- MCP co-pilot, AI assistant, AI-controlled training/inference, external platform connector.
- Real-site qualification and previously excluded roadmap items.

## Validation summary

- Full pytest: 176 passed, 3 skipped, 68 warnings.
- Three skips require `ultralytics`, not installed in this environment.
- `compileall`: passed.
- GPU/provider parity, Windows install and real-site qualification: not performed.
- User Testing Data: not accessed.
