# SolarPV LLM engineering handoff — v2.1.10.34

## How to continue safely

1. Start by reading `README.md`, `AUDIT_v2.1.10.34.md`, `IMPLEMENTATION_LOG_v2.1.10.34.md`, `VALIDATION_v2.1.10.34.md`, and this note.
2. Read `reference/defects-and-remediations.pdf` as user-supplied engineering reference material. It is included in this source ZIP specifically for the next LLM/engineer. Verify every claimed defect against the current code and tests before changing it.
3. Inspect current source and tests; do not assume old `.28` audit items remain unfixed. The `.32` baseline and subsequent `.33/.34` work already fixed/implemented multiple items.
4. Update/extend tests with every source change. Run focused regression modules during intermediate increments. Run the **complete pytest suite every five minor versions**: next full run is `.35`, then `.40`, `.45`, etc. Do not claim a full-suite pass when only focused tests ran.
5. Preserve the user's explicit exclusions and do not access any user testing datasets unless the user supplies a path and authorizes the run.

## User requirements already implemented in this branch

### Folder-driven Make Dataset

The user wants to select one parent directory containing subfolders with orthomosaics and associated JSON annotations, then automatically discover, pair, validate and build datasets. The current builder recursively discovers candidates and routes them by module technology.

### Module-type selection before inference

The inference request requires module technology. Canonical categories are poly/crystalline silicon, thin-film, mixed and other/unknown.

- Thin-film excluded classes: `hotspot`, `diode_failure`, `suspected_soiling`, `shade_induced_module_short_circuit`, `substring_short_circuit`, `single_cell_hotspot`, `multicell_hotspot`, `junction_box_hot`.
- Poly/crystalline silicon excluded classes: `cell_failure`, `full_interior_cell_hot`, `partial_interior_cell_hot`, `full_edge_cell_hot`, `partial_edge_cell_hot`.
- Mixed applies no technology-specific exclusion. It must show a warning that detections may vary by module technology.
- These are per-technology applicability filters, not changes to the global model class map. Keep canonical class names and indices stable; raise a clear error if the configured taxonomy lacks a required class.

### Strict dataset technology separation

Never place poly and thin-film examples in one training dataset folder. Keep separate `Training Data/Datasets/poly/` and `Training Data/Datasets/thin_film/` trees. Supervision groups must include module type as well as active/known-absent class masks. Never mix samples from different technology folders in Mosaic, MixUp or CutMix. If a site contains both technologies, it may be selected as `mixed` for inference, but must be split into separate technology-specific source datasets for training.

## TensorRT direction

The user explicitly asked to keep TensorRT optional for now. Do not add it to default dependencies, standard installers or the required startup path. CUDA ONNX Runtime remains a separate optional installer/profile. TensorRT provider integration should be treated as future optional work, requiring compatible hardware, provider availability checks and FP32/FP16 parity tests.

## Highest-priority remaining work

- Fully extract the inference execution/service logic from `thermoai/api.py` into an independently constructed service object/module. Current worker mode bypasses FastAPI construction/router registration but still initializes shared closures through `create_app(..., worker_mode=True)`.
- Harden long-lived worker supervision and restart/cancellation behavior on Windows.
- Run full pytest at `.35` as the next cadence checkpoint.
- Validate CUDA provider installation and numerical parity on supported NVIDIA/Windows systems.
- Add safe managed cleanup/retention for generated virtual merge folders and reviewed ZIP artifacts; never delete active-job inputs/outputs or paths outside managed cache roots.
- Complete disk-space estimates for dataset merges/copies and other large artifact generation.
- Continue pagination of large-site detections, XYZ tiled orthomosaic viewer, GSD-aware inference, robust multi-view fusion (only with reliable pose metadata), hard-negative mining and thermal contrast normalization.

## Deferred larger features

- Calibrated PIX4Dmapper, PIX4Dmatic and Metashape ray/DSM projection.
- RGB/reflectance/DSM modality bundle and model architecture changes.
- MCP co-pilot, AI assistant, AI-controlled training and inference, external platform connector.
- TensorRT engine provider/cache/installer.
- Explicitly excluded roadmap items #10, #13, #16, #19 and #21.

## Release evidence

v2.1.10.34 focused tests: `66 passed, 10 warnings` across the 11 targeted regression modules named in `VALIDATION_v2.1.10.34.md`. This is not the full suite. The complete suite is scheduled at `.35`.
