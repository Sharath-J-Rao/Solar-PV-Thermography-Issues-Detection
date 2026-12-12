## Current release — v2.1.10.30

The `.29` source resolves the first, 11-page **Full Webapp & Inference Production Audit** findings listed in `AUDIT_v2.1.10.30.md`, except for the explicitly deferred headless-worker extraction, future multi-modal input contract and external Windows/GPU/security acceptance. The separate Regression Analysis Report is the next step. Photogrammetry (#15) remains paused until that second audit pass is packaged. No tests were run or modified and Testing Data was not accessed.


## Previous release — v2.1.10.28

Continued from the recovered v2.1.10.27 source package. This increment contains source changes for inference lifecycle recovery (#12), ONNX provider selection/reporting (#14), Windows deployment preflight (#17), and shared backup/restore/support-bundle path security (#18). The duplicate byte-identical AI-named launcher was removed; the canonical `Launch_Solar_PV_Thermography_Detection_App.bat` remains. Photogrammetry calibration (#15) is deferred. The earlier `.27` review, export, settings and module-association features are retained. No test execution or test-file changes were performed, and Testing Data was not accessed. Independent test-set evaluation remains untouched; GitHub publication is excluded; AI/MCP features remain last.

# v2.1.10.28 status (historical implementation register)

## Implemented in v2.1.10.19

- Images ZIP includes byte-identical original images and separate OBB-annotated copies. Annotated JPEG/PNG files are checked for EXIF main/nested IFDs, GPS, ICC and XMP preservation; TIFF-specific tag/container values are retained in the metadata inventory.
- Raw-image observation IDs persist through registration and map deduplication aliases.
- Detection reconciliation soft-retires stale rows and protects existing detections for failed assets, preserving review history.
- Make Dataset shares inference raster conversion, validates staged images/OBB labels against the canonical 41-class manifest, and promotes output only after validation.
- Reviewed Missed Issues are an opt-in, project-scoped, training-only supplement using the existing annotation exporter and dataset builder.
- Legacy virtual-merge YAML requests are converted to durable source-parent requests before worker launch and again during job recovery. Every run builds a fresh virtual merge; cleanup protects caches referenced by other retryable jobs.
- All 18 existing tests are unchanged; no tests were run or modified. Static checks are detailed in `VALIDATION_v2.1.10.19.md`.



## Inherited security work from v2.1.10.20

- Managed database/settings backup and restore paths are checked with lstat-based regular-file validation; symbolic links and non-regular managed files are rejected before copying or replacing state.
- Support-bundle collection refuses linked log directories/files, verifies file identity after opening before reading the bounded log tail, and confines its output directory beneath the selected application home.
- SQLite diagnostics do not follow a linked database path.
- Added scheduled CodeQL Python and GitHub Actions analysis, high-confidence Bandit scanning, pip-audit checks for inference/imaging, training and localization dependency profiles, and weekly Dependabot updates.
- Version metadata and Windows launch/installer banners are synchronized to 2.1.10.20.
- AI Review Assistant/Gemini remains deferred to the final implementation stage.
- No tests were changed or executed; see `VALIDATION_v2.1.10.20.md`.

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
- Additional vendor-specific ingestion acceptance, broader API/filesystem security review and production operations acceptance.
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


## Implemented in v2.1.10.17

- Make Dataset shares the inference raster conversion range and palette-aware reading; two-band inputs use the shared first-band policy.
- Raster input is read once during tile construction. Staged dataset publication prevents partial output folders blocking later retries.
- Overlap limits are consistent across UI/API/builder and planned tile count is bounded. Omitted tile/issue counts are reported.

## Implemented in v2.1.10.18

- Detect & Review exposes the per-image detection ZIP download after inference completes.
- ZIP file name uses the orthomosaic stem for Option 2 and the raw-image folder name for standalone mode.
- Source image files are byte-for-byte copies; embedded EXIF/GPS and TIFF/ICC/vendor metadata are retained. Matching XMP sidecars are included when present.
- Per-image annotation sidecars, combined JSON/CSV and a metadata-preservation manifest are included. SHA-256 member identity and ZIP CRC are checked before the export is finalized.

## Test policy

No tests were run, added, modified or removed for v2.1.10.18.


# v2.1.10.27 — Module association

- Optional module polygon layer validation and spatial association are integrated into Detect & Review inference.
- Module IDs and association provenance persist in SQLite and inference-job records; reviewer OBB edits/undo refresh the association.
- Association is copied to registered raw-image observations through their canonical map detections and appears in review exports and GeoJSON.
- Real footprint layers are mandatory for identity assignment. Physical module dimensions remain reference metadata only.
- No test suite was run or test file changed for this increment, per the standing user instruction.
