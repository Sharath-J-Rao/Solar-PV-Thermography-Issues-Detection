# Engineering audit — v2.1.10.36

## Addressed in this increment

1. Make Dataset now estimates candidate raster tile storage and checks free space/reserve before creating tile outputs. Preflight data is persisted in the export manifest and returned to callers.
2. Persistent worker dispatch now clears unusable process state on pipe failure, restarts on the next dispatch after exit and closes stale stdin handles.
3. API attach failure delegates to the worker controller for one cleanup path; duplicated process termination logic has been removed.
4. Regression coverage validates low-disk behavior, manifest reporting, process reuse, restart, broken pipe cleanup and stale process identity.

## Open findings

- Inference service execution remains housed in the `create_app` closure in `thermoai/api.py`; `worker_mode=True` avoids FastAPI route/middleware construction but is not a complete service extraction.
- Unit tests cover process controller semantics, but native Windows process handles, shutdown and cancellation acceptance still require Windows CI or a supported workstation.
- Large-site detection pagination, lightweight result persistence, native-GSD tiled orthomosaic viewer and GSD-aware configuration remain open.
- CUDA provider installation/parity requires NVIDIA Windows hardware.
- Pose-weighted geo-NMS must remain disabled when metadata is missing or unreliable.
- Hard-negative export, shared thermal normalization and broader modularization remain open.

TensorRT, calibrated ray/DSM projection, RGB/reflectance modality and AI/MCP items remain deferred as documented in the handoff.
