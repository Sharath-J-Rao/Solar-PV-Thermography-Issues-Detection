# SolarPV LLM engineering handoff — v2.1.10.36

## Start here

Read `README.md`, `STATUS.md`, `AUDIT_v2.1.10.36.md`, `IMPLEMENTATION_LOG_v2.1.10.36.md`, `VALIDATION_v2.1.10.36.md`, this handoff and `reference/defects-and-remediations.pdf`. Verify older audit findings against current code before changing it.

## User requirements to preserve

- TensorRT must remain optional/deferred; do not add it to default dependencies or standard installers. CUDA ONNX Runtime is a separate optional profile.
- Thin-film and poly training folders must remain physically separate; technology is part of augmentation group identity, and Mosaic/MixUp/CutMix must not cross technologies.
- Thin-film exclusions: `hotspot`, `diode_failure`, `suspected_soiling`, `shade_induced_module_short_circuit`, `substring_short_circuit`, `single_cell_hotspot`, `multicell_hotspot`, `junction_box_hot`.
- Poly exclusions: `cell_failure`, `full_interior_cell_hot`, `partial_interior_cell_hot`, `full_edge_cell_hot`, `partial_edge_cell_hot`.
- Mixed inference applies no technology-specific exclusions and warns that detections may vary by module technology. Keep the global 41-class taxonomy and IDs unchanged.
- Recursive Make Dataset discovery must pair orthomosaic and issue GeoJSON in the same source folder and report ambiguities rather than guessing.
- Do not access user Testing Data without an explicitly supplied path and authorization.

## Implemented through `.36`

- Recursive Make Dataset and technology-specific datasets/supervision masks.
- Make Dataset storage preflight before raster tile writes, with estimate persisted in the manifest and returned to API/UI.
- Persistent headless warm worker, bounded raw-frame registration, worker provider cleanup, broken-pipe cache reset, restart after child exit, stale pipe cleanup and process-identity-safe supervisor cleanup.
- Managed retention for stale, unreferenced virtual merges and reviewed ZIPs; training merge and export storage preflight.
- SSE progress, port-resilient startup, phase telemetry and optional CUDA installer/profile.

## Next implementation priorities

1. Extract inference service construction/execution from `thermoai/api.py` into an independent service module; current `worker_runtime.py` still imports `create_app(..., worker_mode=True)` to initialize shared execution closures.
2. Add true process-level Windows acceptance for crash/restart, active cancellation, duplicate dispatch, stale process identity and application shutdown.
3. Paginate detection APIs and keep `jobs.result_json` lightweight.
4. Add native-resolution XYZ tiled orthomosaic serving with editable vector OBB overlays.
5. Add GSD-aware inference configuration/warnings; never silently rescale or change physical measurements.
6. Implement reliable-pose-only geo-NMS weighting and distinct-frame multi-view consensus with provenance.
7. Add hard-negative mining export from verified excluded false positives.
8. Add optional thermal contrast normalization shared across dataset creation and inference.
9. Continue API/UI/store decomposition and enable Ruff/mypy CI gates without regressing supported Windows/Python configurations.
10. Validate CUDA installer and numerical parity on supported NVIDIA Windows machines.

## Test cadence

Update relevant tests with each code change and run focused regression modules between checkpoints. Run the complete pytest suite at `.40`, `.45`, `.50`, etc. `.36` focused result: 43 passed, 4 warnings.

## Deferred

TensorRT integration, PIX4D/Metashape calibrated ray/DSM projection, RGB/reflectance/DSM model architecture, MCP co-pilot, AI assistant, AI-controlled training/inference, external platform connectors and excluded qualification activities.
