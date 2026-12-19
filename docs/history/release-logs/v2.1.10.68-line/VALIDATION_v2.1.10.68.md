# Validation report — v2.1.10.68

## Focused regression suite

Command:

```bash
PYTHONPATH=. pytest -q tests/test_obb_tiling_geo.py tests/test_batch_dataset_creation.py tests/test_grayscale_dataset.py tests/test_inference.py tests/test_export.py tests/test_inference_service_boundary.py tests/test_api_workflows.py tests/test_dataset_index.py tests/test_postprocess_store_api.py
```

Result: **75 passed** in 5.64 seconds.

Coverage includes:

- Ordinary OBB tile duplicate suppression.
- Stitching String Hot fragments across adjacent orthomosaic tiles through the actual `InferencePipeline`.
- Explicit support for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation.
- No same-tile merges, no cross-class merges, no merging of ordinary classes, and gap/orientation guards.
- Stable logical defect IDs, fragment counts, source tile provenance and GeoJSON property export.
- Detection result/API persistence includes logical stitch metadata as explicit measurement fields.
- Transitive stitching of multi-tile strings while preventing multiple detections from the same tile entering one logical cluster.
- Parent-feature identity stored in Make Dataset manifest across tile fragments.
- Existing `.67` balanced dataset creation, grayscale mirror, PNG, training/inference service and API/export regressions.

FastAPI emits existing `on_event` deprecation warnings in API tests; these are warnings, not failures in this focused run.

## Static / release checks

- `python -m compileall -q thermoai tests`: passed.
- Active package/installer/launcher version markers: **10/10** set to `2.1.10.68`.
- The complete project test suite was attempted but exceeded the execution time limit. **No full-suite pass is claimed.**

## Interpretation boundary

YOLO-OBB's standard label format does not provide cross-image object identity supervision. Make Dataset preserves the same source parent ID across per-tile fragments as manifest metadata. The inference postprocessor then groups compatible detections using class, different source tiles, major-axis orientation and class-specific gap thresholds. This is a geometric reconstruction heuristic, not a semantic guarantee that two nearby detections belong to the same electrical string/table. Tune and verify thresholds using labelled site layouts.

No RTX 4090 throughput/accuracy benchmark, production orthomosaic generalization acceptance, or target Windows/CUDA process acceptance is claimed by this release.
