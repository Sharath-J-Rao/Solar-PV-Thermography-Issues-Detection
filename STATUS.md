# v2.1.10.16 status

## Implemented in v2.1.10.15

- SQLite schema v6 adds `detections.retired_at` as a forward-only, nullable soft-retirement field and an index for active detections. Existing detection and review-event records are preserved.
- Inference persistence reconciles each non-empty authoritative result snapshot: detections absent from the new snapshot are retired, returning detection IDs are reactivated, and records belonging to another run are rejected.
- Empty asset snapshots and duplicate detection identifiers are rejected before reconciliation can retire prior detections.
- Active detections remain the default API listing; `include_retired=true` exposes historical detections for audit. Retired detections are read-only.
- Run lineage reports total, active and retired detection counts.
- A duplication audit consolidated dataset class-name parsing in `config.normalize_dataset_class_names` and compatible pairwise augmentation source selection in a shared mixin. CopyPaste flip mode remains independent of pairwise compatibility checks.

## Carried forward from v2.1.10.14

- Optional Detect & Review module length/height capture and multiple named dimension sets (up to 20), persisted through inference results and exports.
- Module dimensions remain context metadata; they do not reshape OBB geometry without calibrated image-to-module association.

## Protected existing capabilities

- 41-class taxonomy and YOLO26-OBB architecture.
- N/S/M/L/X model options and all seven optimizer options.
- Automatic folder-level supervision across both OBB heads.
- Compatible Mosaic, MixUp and CutMix; CopyPaste mixup selection remains compatible, while flip mode is independent.
- Optimizer-step classifier-row/state protection remains unchanged.
- Make Dataset Hotspot remapping toggle; Coldspot excluded.
- Three inference modes and raw-image-primary Option 2 with orthomosaic gap-fill.
- `.pt` and ONNX inference backend paths and advanced localization fallback chain.

## Still outstanding

- Full persistence/migration acceptance on copies of real prior-version databases.
- Complete GUI end-to-end review-to-training acceptance and validation-split leakage acceptance.
- Real `.pt`/ONNX, CPU/CUDA and clean Windows deployment verification.
- Real-flight localization and independent control-point accuracy verification.
- DJI/FLIR/Sentera radiometric adapters and reference-temperature validation.
- Ingestion boundary hardening, broader API/filesystem security and production operations acceptance.
- Make module dimension entry compulsory in the final version; any geometry adjustment requires validated image-to-module calibration.
- External platform connector, deferred until its interface is available.

## Test policy

No test files were touched and no tests were executed for this increment. Static source checks and packaging checks are recorded in `VALIDATION_v2.1.10.15.md`.


## Implemented in v2.1.10.16

- Ingestion validates file identity, supported type, dimensions, raster band count and geotransform before hashing. Still-image pixel limits apply only to ordinary image files; windowed GeoTIFFs remain supported.
- Raster band selection and pixel windows are validated; NaN/Inf raster values are excluded from validity masks. Palette access checks band bounds and complete lookup-table coverage.
- Annotation tile rendering reuses the already-inspected asset kind and does not re-hash the full source for each tile.
- Filesystem containment is centralized and symlink-aware for Label Inspector paths, training run folders, prepared virtual datasets and cache cleanup.
- The inference-only dependency profile was already present and remains separate from the training stack.

## Still requiring production validation

- Representative prior-version database migration and disaster-recovery acceptance.
- Actual ONNX Runtime `.pt` parity, CPU/CUDA provider qualification and clean-machine inference-only installation.
- Windows clean-machine installation and process lifecycle acceptance.
- DJI/FLIR/Sentera adapters with vendor reference data and radiometric accuracy verification.
- Native LightGlue/PyCOLMAP runtime and real-flight control-point validation.
- Real-site precision/recall and production-scale performance.

No tests were run, edited or added for v2.1.10.16.
