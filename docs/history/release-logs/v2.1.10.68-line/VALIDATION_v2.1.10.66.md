# Validation — v2.1.10.66

## Focused dataset-preparation regression group

Command:

`python -m pytest -q tests/test_grayscale_dataset.py tests/test_full_taxonomy_training.py tests/test_batch_dataset_creation.py`

Result: **27 passed** (re-run during release packaging).

Coverage includes:
- Per-technology holdout counts for unequal Poly and Thin-film source totals.
- Class-coverage enforcement within each technology, preventing cross-technology coverage leakage.
- Image/label `_gray` suffix mapping and georeference sidecars.
- Byte-for-byte copy of already-grayscale and grayscale-palette image files.
- Conversion of colour RGB and colour-palette images to grayscale.
- YAML root, image-list and export-manifest path rewrites.
- Skip of a complete unchanged mirror and repair after source content changes.
- Excluding the mirror from normal parent scans while allowing explicit mirror-root selection.
- OpenCV three-channel decoding of grayscale and paletted images.
- Single-site and batch Make Dataset mirror integration.

## Additional focused regression group

Command:

`python -m pytest -q tests/test_grayscale_dataset.py tests/test_full_taxonomy_training.py tests/test_batch_dataset_creation.py tests/test_training_worker_service.py tests/test_inference_service_boundary.py tests/test_worker_control.py tests/test_palette_radiometry.py tests/test_training_control.py tests/test_ai_training_advisor.py tests/test_supervision_manifest.py tests/test_api_workflows.py`

Result: **89 passed** (re-run during release packaging; includes the dataset suites and is a consolidated selection, not an additive count).

## Static and UI checks

- `python -m compileall -q thermoai tests`: passed.
- Extracted embedded JavaScript from `thermoai/web/index.html` and checked with `node --check`: passed.
- Default training batch: base setting 8; built-in RGB/IR CPU/GPU presets 8.
- OpenCV smoke tests verified grayscale and P palette images decode as 3-channel BGR.
- Ruff is not installed; no Ruff result is claimed.

## Full-suite status

A full `python -m pytest -q` attempt reached the environment execution time limit before completion. It produced no completed full-suite summary. **No full-suite pass is claimed.**

## Target-environment limitations

- No RTX 4090/CUDA training run was performed here.
- No supported Windows desktop, Windows installer/reparse-point acceptance, or production dataset was available.
- Grayscale/paletted loading was validated at the OpenCV image-decode boundary, not by completing an Ultralytics GPU training run.
- Real-site precision/recall and generalization remain unverified.
- MCP desktop-host, identity/RBAC, full API/worker architecture and multi-node storage acceptance remain open.

## Package integrity

Final release archive: `SolarPV_v2_1_10_66.zip`. ZIP CRC/integrity check passed with `ZipFile.testzip()` returning no corrupt member. The archive was recreated from the release tree with test caches, bytecode and repository metadata excluded.


## Re-run notes

- Dataset preparation / holdout / Make Dataset: `27 passed` in 1.49 s. Four FastAPI `on_event` deprecation warnings were emitted by pre-existing API shutdown registration; no test failed.
- Consolidated dataset/training/worker/palette/API selection: `89 passed` in 25.05 s. Thirty-eight FastAPI shutdown deprecation warnings were emitted; no test failed.
- Deployment preflight plus grayscale and batch Make Dataset selection: `16 passed` in 4.13 s (overlapping tests; not additive).
