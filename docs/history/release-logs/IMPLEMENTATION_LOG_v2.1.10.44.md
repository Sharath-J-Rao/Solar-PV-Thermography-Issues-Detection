# Implementation log — v2.1.10.44

## Release preparation
- Promoted the active source metadata from v2.1.10.43 to v2.1.10.44.
- Preserved historical release notes and versioned audit files unchanged.
- Added the user-supplied nine-page v2.1.10.38 code audit PDF to `reference/` alongside the field defect reference.
- Retained severity-free reviewer guidance: class taxonomy, technology-specific notes, inspection-priority reference where stated by the source, field checks, safety cautions and source-page pointers only.

## Source changes included
- Shared raster display-profile path for inference, annotation, dataset creation and native XYZ viewing.
- Explicit Rasterio channel layout and dataset-mask/alpha validity intersection.
- Multi-band source display handling without edge-width channel heuristics.
- Rasterio thread-local handle cache for concurrent XYZ tile requests.
- 1024×1024 default profile for new installations while preserving saved profile settings.
- OBB containment-aware deduplication and same-tile high-IoU safety filtering; internal tile-edge rejection remains strict.
- Explicit ONNX rejection of unnormalized uint16/float32 input.
- Cancellation propagation fix.
- Cached class-map loading and one-time ONNX class validation.
- Reviewer-confirmed hard-negative export with normalized RGB crops and source provenance.
- Distinct-frame multi-view consensus metadata and conservative candidate promotion.
- Shared optional thermal contrast profile with the legacy percentile profile as default.
- Project-owned inference evidence sidecars with backup/restore/retention handling and legacy-path compatibility.
- Hosted-mode auth/path jail and hosted startup path, with desktop as default.
- Thread-safe label backup registry and broader Ultralytics compatibility validation.

## Verification policy
Per explicit user instruction, no tests were run and the test suite was not modified. Only archive-level integrity checks will be performed before publication. This is not a test or production-readiness certification.
