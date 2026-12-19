# SolarPV LLM engineering handoff — v2.1.10.35

## Start here

Read `README.md`, `AUDIT_v2.1.10.35.md`, `IMPLEMENTATION_LOG_v2.1.10.35.md`, `VALIDATION_v2.1.10.35.md`, this handoff and `reference/defects-and-remediations.pdf` before making changes. Verify all findings against current code; older audit reports describe historical versions.

## Test cadence

- Update regression tests alongside every source change.
- Run focused tests during each intermediate version.
- Run the complete pytest suite at `.40`, `.45`, `.50`, etc. `.35` full suite has just passed.
- Do not access user Testing Data unless the user explicitly supplies a path and authorizes processing.

## User requirements to preserve

- Keep TensorRT optional and deferred; do not add it to default dependencies or installers.
- Keep CUDA ONNX Runtime as a separate optional profile and never install CPU/CUDA/DirectML ONNX Runtime distributions together.
- Thin-film inference excludes: `hotspot`, `diode_failure`, `suspected_soiling`, `shade_induced_module_short_circuit`, `substring_short_circuit`, `single_cell_hotspot`, `multicell_hotspot`, `junction_box_hot`.
- Poly/crystalline silicon excludes: `cell_failure`, `full_interior_cell_hot`, `partial_interior_cell_hot`, `full_edge_cell_hot`, `partial_edge_cell_hot`.
- Mixed inference uses no technology-specific exclusions and displays that detections may vary by module technology.
- Keep the global 41-class taxonomy and class indices unchanged.
- Training data must remain physically separated under `Training Data/Datasets/poly/` and `Training Data/Datasets/thin_film/`. Technology is part of augmentation group identity. Never mix cross-technology samples in Mosaic, MixUp or CutMix.
- Recursive folder-driven Make Dataset discovers orthomosaic/JSON pairs; ambiguous pairs must not be guessed.

## Implemented through `.35`

- Headless worker host, warm persistent serial inference worker, bounded image registration.
- Recursive Make Dataset, module-type inference filtering and technology-isolated supervision masks.
- SSE progress with polling fallback, port-resilient startup, phase telemetry.
- Export disk-space preflight and deployment low-space warning.
- Fail-closed managed retention for expired `virtual_merge_*` directories and stale superseded reviewed ZIP revisions.
- Training virtual-merge staging disk estimate for copied registered negative samples.
- Inference worker adapter/provider cleanup on graceful process stop/EOF/stream error.

## Next implementation priorities

1. Extract inference service construction and execution logic from `thermoai/api.py` into a clean independent service module. Keep FastAPI route definitions as thin wrappers and preserve the same persistence contracts.
2. Add process-level worker crash/restart, cancellation during active work, stale process identity, duplicate dispatch and Windows shutdown tests.
3. Add Make Dataset output-size estimation based on raster dimensions/bands/dtype and tile overlap before writing tile images; also estimate training archive/copy outputs.
4. Paginate large-site detection APIs and keep job result JSON lightweight.
5. Add native-resolution XYZ tiled orthomosaic viewing with vector OBB overlay.
6. Add GSD-aware warnings/configuration; do not silently rescale or alter physical measurements.
7. Implement geo-NMS weighting only when camera angle/pose and frame-center metadata are reliable; skip weighting when absent.
8. Add multi-view consensus only with distinct-frame provenance, conservative thresholds and no single-frame promotion below the configured confidence.
9. Add hard-negative mining export from verified excluded false positives.
10. Add optional thermal contrast normalization shared between dataset generation and inference.
11. Continue API/UI/store modularization and activate Ruff/mypy quality gates without breaking current Windows/Python support.
12. Validate optional CUDA installation and provider parity on actual supported NVIDIA/Windows machines.

## Deferred larger work

- TensorRT integration remains an optional future path only.
- PIX4Dmapper/PIX4Dmatic/Metashape calibration and ray/DSM projection.
- RGB/reflectance/DSM ModalityBundle and model architecture changes.
- MCP co-pilot, AI assistant, AI-controlled training/inference, external platform connectors.
- Real-site and previously excluded qualification items.

## Release evidence

`.35` full-suite result: 176 passed, 3 skipped, 68 warnings. Three skipped tests require optional `ultralytics`. Windows/GPU/production acceptance remains unverified. See audit and validation report for details.
