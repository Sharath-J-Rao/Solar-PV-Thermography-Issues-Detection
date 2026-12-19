# SolarPV LLM engineering handoff — v2.1.10.37

## Start here

Read `README.md`, `STATUS.md`, `AUDIT_v2.1.10.37.md`, `IMPLEMENTATION_LOG_v2.1.10.37.md`, `VALIDATION_v2.1.10.37.md`, this handoff and `reference/defects-and-remediations.pdf`. Verify older audit findings against the current source and tests before changing behavior.

## User requirements to preserve

- TensorRT remains optional/deferred. Do not add it to default dependencies or standard installers. CUDA ONNX Runtime is a separate optional profile.
- Thin-film and poly training folders stay physically separate. Technology is part of the augmentation group identity; Mosaic/MixUp/CutMix must not cross technologies.
- Thin-film exclusions: `hotspot`, `diode_failure`, `suspected_soiling`, `shade_induced_module_short_circuit`, `substring_short_circuit`, `single_cell_hotspot`, `multicell_hotspot`, `junction_box_hot`.
- Poly exclusions: `cell_failure`, `full_interior_cell_hot`, `partial_interior_cell_hot`, `full_edge_cell_hot`, `partial_edge_cell_hot`.
- Mixed inference applies no technology-specific exclusions and warns that detections may vary by module technology. Keep the global 41-class taxonomy and IDs unchanged.
- Recursive Make Dataset discovery pairs orthomosaic and issue GeoJSON in the same source folder; report ambiguities rather than guessing.
- Do not access user Testing Data without an explicitly supplied path and authorization.
- GSD is advisory only. Do not resample source pixels or silently alter map geometry/physical measurements to make GSD values match. Missing GSD must remain unavailable, not guessed.

## Implemented through `.37`

- Recursive Make Dataset with module-technology-aware source separation/supervision masks.
- Persistent headless warm worker, bounded raw-frame registration and worker lifecycle recovery.
- Managed retention and disk-space preflights for training merges, reviewed ZIP export and Make Dataset raster tiles.
- SSE progress, port-resilient startup, stage telemetry and optional CUDA installer/profile.
- Additive keyset detection pagination API with a composite index. Existing full-list endpoint preserved.
- Native GSD captured by Make Dataset, aggregated across training source folders and stored in model metadata.
- Inference compares measured orthomosaic GSD with model training GSD and warns only for a verified difference above `SOLARPV_GSD_SCALE_WARNING_FACTOR` (default 2.0).

## Next implementation priorities

1. Migrate Detect & Review UI to the paginated detections endpoint, including server-side filters and selection/edit handling.
2. Decouple `jobs.result_json` from large detection arrays; persist lightweight job summaries and load detections/assets through indexed paginated queries.
3. Add native-resolution XYZ tiled orthomosaic serving with editable vector OBB overlays.
4. Extract inference service construction/execution from `thermoai/api.py`; worker host should not need to call `create_app` even in worker mode.
5. Add native Windows process acceptance for crash/restart, active cancellation, duplicate dispatch, stale process identity and application shutdown.
6. Implement pose-weighted geo-NMS only when camera pose/angle and frame-centre metadata are reliable.
7. Add distinct-frame multi-view consensus with provenance and conservative confidence thresholds.
8. Add hard-negative mining export from verified excluded false positives.
9. Add optional thermal contrast normalization shared by dataset creation and inference.
10. Continue API/UI/store decomposition and Ruff/mypy CI gates; validate CUDA installer and provider parity on supported hardware.

## Test cadence

Update tests with every code change and run focused regression modules for each batch. Run the full pytest suite at `.40`, `.45`, `.50`, etc. `.37` focused result: 72 passed, 20 warnings; compileall passed.

## Deferred

TensorRT integration, PIX4D/Metashape calibrated ray/DSM projection, RGB/reflectance/DSM model architecture, MCP co-pilot, AI assistant, AI-controlled training/inference, external platform connector and excluded qualification activities.
