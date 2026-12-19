# Engineering audit — SolarPV v2.1.10.34

## Release assessment

This is an intermediate source-level implementation increment. It is not a claim of production qualification. Focused validation passed 66 tests across 11 targeted modules. The full suite is due in v2.1.10.35 according to the requested five-minor cadence.

## Implemented / carried forward

1. **Headless inference execution host:** worker mode avoids constructing a FastAPI app/router and uses a minimal host/decorator shim. The execution closure and service initialization are still coupled to `thermoai/api.py`; extracting those into an independent inference service module remains open.
2. **Warm persistent worker:** long-lived serial child process retains process-local model adapter/session cache between jobs. It is serial because training/inference share one accelerator slot.
3. **Bounded frame registration:** reusable synchronized overview features and bounded thread pool, maximum four workers, stable result ordering.
4. **Module-technology-aware workflow:** required inference technology selection; canonical class-name filtering; mixed warning. Dataset builder recursively discovers source orthomosaic/JSON pairs and writes technology-specific training buckets. The technology key is part of supervision identity, preventing cross-technology augmentation groups.
5. **SSE progress:** persisted event stream with snapshot/replay/heartbeat/terminal closure; UI uses SSE with polling fallback.
6. **Port-resilient startup:** verified instance reuse and OS-selected loopback port when default is unavailable.
7. **Stage telemetry:** monotonic duration aggregation per inference phase, live progress and completed result metadata.
8. **Disk guardrails:** preflight low-space warning plus pre-allocation check for image-detection ZIP render/output with configurable reserve.
9. **Optional CUDA profile:** CUDA ONNX Runtime installer included and validated as an available versioned source file. It replaces the selected ONNX Runtime package; TensorRT is not installed or enabled.

## Important technology rules to preserve

- Thin-film excluded canonical classes: `hotspot`, `diode_failure`, `suspected_soiling`, `shade_induced_module_short_circuit`, `substring_short_circuit`, `single_cell_hotspot`, `multicell_hotspot`, `junction_box_hot`.
- Poly/crystalline-silicon excluded canonical classes: `cell_failure`, `full_interior_cell_hot`, `partial_interior_cell_hot`, `full_edge_cell_hot`, `partial_edge_cell_hot`.
- Do not change the global 41-class taxonomy or renumber classes to apply these filters.
- Mixed inference must not apply either technology's exclusion mask; show the warning that detections may vary by module technology.
- Never combine poly and thin-film training samples in one training dataset folder. Use separate `Training Data/Datasets/poly/` and `Training Data/Datasets/thin_film/` trees. Technology is part of augmentation group identity; do not pair across technologies in Mosaic, MixUp or CutMix.
- Mixed sites must be split into technology-specific training sources before training. Mixed remains an inference selection, not a combined training label.

## Remaining work

### High priority

- Extract inference execution/service construction out of `api.py` fully; keep shared request validation and business logic testable without API route-registration indirection.
- Add worker supervision tests for repeated jobs, worker crash/restart, cancellation during active work, stale process identity and safe shutdown on Windows.
- Run full test suite at v2.1.10.35 and resolve any regressions before declaring the cadence checkpoint green.
- Test optional CUDA installer on supported Windows/NVIDIA machine and run ONNX CPU/CUDA parity checks on representative thermal inputs.
- Add managed retention of expired generated `virtual_merge_*` cache folders and reviewed ZIP revisions, with strict path ownership/active-job checks before deletion.
- Complete disk-space estimates for training dataset copy/merge operations and other large exports; current hard preflight protects image-detection ZIP generation and deployment preflight reports a low-space warning.

### Medium priority

- Reduce duplicated result JSON and deliver detections through indexed, paginated API queries.
- Add native-GSD tiled XYZ orthomosaic display.
- Add GSD-aware inference configuration/warnings.
- Improve geo-NMS with reliable camera angle and center-frame metadata only; do not infer missing pose metadata.
- Add multi-view consensus only with distinct-frame provenance and controlled recall floors.
- Add hard-negative mining export from reviewed false positives.
- Add optional consistent thermal contrast normalization shared by dataset preparation and inference.
- Continue APIRouter/UI/store module decomposition and enforce Ruff/mypy/CI gates.

### Deferred by user/roadmap

- TensorRT provider, engine cache and installer. Keep optional and out of the default install.
- Calibrated PIX4Dmapper/PIX4Dmatic/Metashape ray-to-DSM projection.
- RGB/reflectance/DSM modality bundle and model architecture changes.
- MCP co-pilot, AI assistant, AI-controlled training/inference and external platform connector.
- Real-site accuracy/throughput qualification and the previously excluded roadmap items #10, #13, #16, #19 and #21.

## Known warnings / limitations

- Focused test run reports ten FastAPI `on_event` deprecation warnings; migration to lifespan handlers remains a maintenance task.
- Full suite not run at .34 by design. Full suite due at .35.
- Windows, GPU/provider parity, external drone fleet sensor combinations and production data were not qualified in this environment.
