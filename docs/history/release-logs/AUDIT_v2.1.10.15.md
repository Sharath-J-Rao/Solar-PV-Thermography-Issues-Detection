# Engineering audit — v2.1.10.15

## Implemented in this increment

- Non-destructive detection reconciliation with schema v6 soft retirement.
- Read-only access to retired detection rows and active/retired counters in lineage.
- Guard against empty snapshots that could otherwise retire all detections for a run.
- Duplicate detection identifiers remain rejected within one persisted result.
- Shared dataset class-name normalization and shared compatible pair-augmentation source selection.

## Duplication audit decisions

The audit compared application function/class AST bodies and reviewed recurring names. These are not automatically equivalent just because names match.

| Candidate | Finding | Decision |
|---|---|---|
| `training._class_names` / `supervision._class_names` | Same domain parsing rule, previously separate implementations | Consolidated into `config.normalize_dataset_class_names`; wrappers preserve domain exceptions. |
| Compatible MixUp/CutMix `__call__` and `get_indexes` | Same pairwise same-mask requirement | Consolidated into `_CompatiblePairAugmentation` / `_CompatiblePairSource`. |
| Compatible CopyPaste `get_indexes` | Same compatible partner selection; flip mode has different requirements | Shares `_CompatiblePairSource`, but its `__call__` remains separate so flip mode does not require a second image. |
| `_CompatibleMosaic.get_indexes` | Selects `n-1` partners and uses the Mosaic buffer; not equivalent to pairwise augmentation | Retained separately. |
| Router-local `fail` helpers | Small identical HTTPException adapters scoped to separate routers | Retained; centralizing them would add cross-router utility coupling for negligible gain. |
| `SettingsStore`, `UIStateStore`, `NegativeSampleStore` `_read`/`_write` | Similar names but different schemas, validation and storage contracts | Retained. |
| Store methods and API endpoint wrappers (`create_project`, `create_run`, `review_detection`, `get_run_lineage`) | Persistence operations versus HTTP request/response adapters | Retained. |
| PyTorch and ONNX `predict_batch`/`load` implementations | Different runtimes, preprocessing/output contracts and error paths | Retained behind their existing backend interface. |
| `inference.read_window` variants | Separate raster/image reader paths with different I/O constraints | Retained. |

## Outstanding items not solved by this increment

1. Representative prior-version SQLite migration and disaster-recovery acceptance.
2. GUI workflow acceptance for review-to-training and validation-split isolation.
3. Real `.pt`/ONNX parity and CPU/CUDA provider qualification.
4. Clean Windows deployment and process lifecycle acceptance.
5. Native LightGlue/PyCOLMAP and control-point accuracy verification.
6. DJI/FLIR/Sentera sensor adapters and reference radiometric verification.
7. Ingestion boundaries, broader API/filesystem security and operational acceptance.
8. Module dimensions remain optional and are not used to reshape OBB polygons until pixel/module calibration is available.
9. External platform integration remains deferred until its interface is supplied.

## Test policy

No tests were run, modified or added for this increment. Static validation is not a substitute for runtime acceptance.
