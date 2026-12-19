# Application-wide duplication audit — v2.1.10.15

## Scope and method

Reviewed every Python module under `thermoai/`. An AST-based inventory identified repeated function/class names and exact normalized function-body matches. Each candidate was then classified by responsibility before deciding whether consolidation was safe. Repeated names alone were not treated as defects.

## Consolidated in v2.1.10.15

### Dataset class-name parsing

`training.py` and `supervision.py` previously maintained separate class-name list/indexed-map parsing logic. Both now delegate to `config.normalize_dataset_class_names`.

- Numeric map keys must be contiguous from zero.
- Boolean and malformed indices are rejected.
- Names must be non-empty and unique.
- A declared `nc` value must match the number of names when supplied.
- `training.py` translates `ConfigError` into `TrainingDataError`.
- `supervision.py` translates `ConfigError` into `SupervisionManifestError`.
- Canonical 41-class order validation remains a separate policy check; normalization does not replace the taxonomy validator.

### Compatible pair augmentations

`MixUp`, `CutMix` and MixUp-mode `CopyPaste` previously repeated compatible-index selection. Pairwise MixUp/CutMix also repeated the same “at least two compatible sources” guard.

- `_CompatiblePairSource` now owns the common index selection.
- `_CompatiblePairAugmentation` owns the pairwise guard and delegates to the underlying Ultralytics transform through MRO.
- `_CompatibleMixUp` and `_CompatibleCutMix` use the shared pairwise implementation.
- `_CompatibleCopyPaste` shares source selection but retains its own mode-aware `__call__`, so flip mode does not incorrectly require a second image.
- `_CompatibleMosaic` remains separate because it selects `n-1` candidates and applies Mosaic buffer semantics.

## Reviewed and intentionally retained

| Repeated name / area | Why it is not a duplicate implementation | Decision |
|---|---|---|
| Router-local `fail()` helpers | Tiny request-router-scoped HTTP exception adapters | Retain; no new shared API utility dependency for negligible code savings. |
| `build_router()` in `annotation.py` and `labelinspector.py` | Separate endpoint families, schemas and path/label workflows | Retain. |
| `_read()` / `_write()` in settings, UI-state and negative-sample stores | Different persistence formats, validation and atomicity requirements | Retain. |
| `create_project()`, `create_run()`, `review_detection()` and `get_run_lineage()` in store/API | Store mutations/queries versus HTTP endpoint adapters | Retain. |
| `load()` in `onnx_detector.py` | Separate backend/adapter classes and distinct input/output lifecycle | Retain. |
| `predict_batch()` in `yolo26_obb.py` and `onnx_detector.py` | PyTorch and ONNX Runtime have different preprocessing, tensor/provider and result-decoding contracts | Retain behind the detector interface. |
| `read_window()` in `inference.py` | Different raster-window and image-reader pathways | Retain. |
| `_CompatibleMosaic.get_indexes()` | Multi-part selection and buffer-aware; not equivalent to one-partner selection | Retain. |

## Remaining architecture review

This audit addresses verified source-level duplication candidates, not all potential design simplification. Further refactoring should be driven by profiling and call-graph evidence. Avoid consolidating backend-specific or storage-specific adapters solely because they share names or similar short bodies.

## Test policy

No test files were modified and no tests were executed for this audit.
