# SolarPV v2.1.10.37 release notes

## Added

- Bounded, keyset-paginated detection API for large runs, plus a composite SQLite index and cursor validation.
- Native GSD measurement for projected and geographic coordinate reference systems.
- GSD provenance in Make Dataset YAML/export metadata, virtual training manifests, training run metadata and registered model metadata.
- Inference-time scale comparison and a UI warning when measured orthomosaic GSD differs from the model's training median beyond the configured factor.
- Regression tests for pagination, GSD aggregation, metadata preservation and warning behavior.

## Compatibility and safeguards

- Existing full-list detection API remains intact; the review UI migration to page navigation is a separate pending task.
- GSD is advisory only. Missing measurements do not trigger guesses or warnings. No source pixels, geospatial coordinates, OBBs or physical measurements are rescaled.
- TensorRT remains optional/deferred; CUDA ONNX Runtime remains a separate optional installation profile.

## Validation

Focused cross-area suite: 72 passed, 20 warnings. Python compilation passed. The next full pytest checkpoint is `.40`. Windows/GPU and real-site acceptance remain outstanding.
