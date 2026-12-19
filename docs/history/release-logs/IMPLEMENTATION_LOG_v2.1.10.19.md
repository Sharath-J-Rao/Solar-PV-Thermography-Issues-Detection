# Implementation log — v2.1.10.19

## Scope

This increment completes the five requested workstreams together, carries forward the v2.1.10.18 product behaviour, and fixes the stale `virtual_merge_.../data.yaml` training-path failure. It does not replace the v2.1.10.2 feature baseline.

## Implemented changes

### 1. Image-detection ZIP: untouched originals + OBB-annotated copies

- The inference result exposes the existing `Images ZIP` download action in Detect & Review.
- The ZIP is named from the orthomosaic stem in Option 2, or the selected image-folder name in standalone image inference.
- `images/` stores original source images byte-for-byte. Their SHA-256 hashes are checked after they are read back from the ZIP.
- `annotated_images/` stores a separate rendered image with OBB polygon outlines and class, confidence, review status and detection ID labels. Original source files are never modified.
- Standard EXIF main, ExifIFD, InteropIFD and GPSIFD values are carried into annotated JPEG/PNG output and compared tag-for-tag after saving. GPS decimal latitude/longitude, ICC profile and embedded XMP are also checked. XMP sidecars are retained separately.
- Complete source TIFF tag/container metadata is recorded in the per-image metadata inventory. TIFF-specific container tags that have no equivalent in an annotated PNG are recorded in the inventory; the original TIFF remains byte-identical in `images/`.
- Per-image JSON sidecars retain original image-pixel OBB coordinates. Combined `detections.json`, `detections.csv`, manifest and metadata inventories accompany the images.
- Stable source-frame detection IDs are propagated into map detections; when map deduplication combines multiple raw-frame observations, source observation IDs are retained as aliases.

### 2. Detection persistence and lineage safety

- Detection reconciliation is non-destructive: detections missing from a new successful snapshot are soft-retired instead of deleted.
- Reviewer decisions, notes and review-event history remain attached to their records. Reappearing IDs can be reactivated.
- Failed/decode-error assets are protected from stale-detection retirement; an inference failure is not interpreted as a successful empty scan.
- Asset links and detection records preserve coordinate space, CRS, affine transform, source type, registration details and source-frame identity.
- The active detection view remains the default; retired records remain available through the audit view.

### 3. Make Dataset correctness gate

- Raster reading reuses the inference asset reader and an asset-wide display range, so identical source values are not independently stretched per tile.
- Palette, one-band, two-band, three-band and four-band raster handling follows the same conversion policy as inference.
- The source raster is held open while tiles are generated rather than re-inspected/re-hashed for every tile.
- The output is built in a unique staging directory and promoted only after YAML, manifest, PNG tiles and OBB labels pass structural validation.
- The promotion gate verifies the canonical 41-class ordering, paths, PNG decoding/dimensions, OBB row shape, valid class index and finite normalized coordinates, and count consistency.
- High-overlap tile grids are bounded by the 80% UI/API overlap limit and a 50,000-window preflight ceiling. Candidate, written and omitted tiles/features are reported.
- The ten selected Make Dataset classes map to the existing Hotspot class only when the toggle is enabled. Coldspot is not in the mapping. The canonical 41-class taxonomy is unchanged.

### 4. Reviewed Missed Issues → training

- The existing Draw Box and annotation storage workflow remains the only correction-entry path.
- The Train → Scan & Prepare option controls whether project-scoped Reviewed Missed Issues datasets are added.
- The API discovers reviewer datasets from the project-owned review folder and passes them as training-only supplemental YAMLs to the existing virtual dataset builder.
- Server-generated dataset manifests, not browser-provided source lists, are used for run lineage. Reviewer-derived samples remain excluded from validation.
- Existing annotation exporter and dataset builder are reused; no competing review-dataset exporter was introduced.

### 5. Duplication audit/consolidation

- The existing `.15` consolidation remains in place: class-name parsing is centralized in `config.normalize_dataset_class_names`; compatible pairwise augmentation source selection is shared; CopyPaste flip mode remains distinct.
- The application-wide review retains intentional adapters with different contracts (PyTorch vs ONNX inference, endpoint-local error wrappers, separate persistence stores) rather than merging them solely because they have similar names.
- See `DUPLICATION_AUDIT_v2.1.10.19.md` for the keep/consolidate decisions.

### 6. Training 422: stale virtual-merge path recovery

- New UI requests submit the original `dataset_parent`, not the disposable preview `data.yaml` path. The scan response returns `source_parent`; the UI writes that durable path back to the dataset-parent field.
- The API normalizes legacy requests before it creates/persists a worker job. An app-owned `cache/datasets/virtual_merge_.../data.yaml` path is replaced by the validated original source parent recovered from the server preparation summary.
- The worker repeats normalization for older jobs resumed from persisted contexts after restart. It does not reuse a temporary virtual-merge YAML even when that cache still exists; it builds a fresh run-owned merge.
- A stale cache is never treated as the dataset source. If the old summary cannot identify existing source dataset folders/YAMLs, the API returns an actionable 422 asking the user to select the real Datasets parent and scan again.
- Automatic cleanup checks other queued/running/cancelling/interrupted job records before deleting a generated folder. Referenced caches are preserved; if reference inspection fails, cleanup fails closed.
- Existing `.pt` checkpoint paths are not modified by this dataset-path normalization.

## File-by-file change log

| File | Change |
|---|---|
| `thermoai/export.py` | Separate annotated image rendering; nested EXIF/GPS/ICC/XMP checks; per-image metadata inventory; original and annotated ZIP hash verification; combined annotation sidecars. |
| `thermoai/inference.py` | Stable source-frame IDs, propagation of IDs through mapped raw-image detections. |
| `thermoai/obb.py` | Preserve source observation aliases when deduplicating mapped OBBs. |
| `thermoai/store.py` | Non-destructive detection reconciliation, failed-asset protection, review-history preservation and active/retired asset lineage. |
| `thermoai/dataset_builder.py` | Inference-consistent raster conversion, one-reader build, staged output and strict pre-promotion dataset validation. |
| `thermoai/api.py` | ZIP registration/download result wiring, review-data training inclusion, durable dataset-parent recovery, pre-launch legacy request normalization, cleanup reference protection. |
| `thermoai/training.py` | Return `source_parent`; infer/validate original parent from legacy preparation summaries. |
| `thermoai/ui.py` | Images ZIP action and summary; durable dataset-parent submission; scan summary source-parent retention; reviewed-miss training option retained. |
| `thermoai/__init__.py` | Application version `2.1.10.19`. |
| `pyproject.toml` | Distribution version `2.1.10.19`. |
| `Launch_SolarPV_Thermography_AI.bat` | Launcher title and `APP_VERSION` updated to `.19`. |
| `Launch_Solar_PV_Thermography_Detection_App.bat` | Launcher title and `APP_VERSION` updated to `.19`. |
| `Install_Training_Components.bat` | Installer title and `APP_VERSION` updated to `.19`. |
| `Install_Advanced_Localization_Components.bat` | Installer title and `APP_VERSION` updated to `.19`. |
| `README.md` | `.19` release summary and limitations. |
| `STATUS.md` | Current `.19` implementation state and pending acceptance. |
| `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` | Outstanding register updated to show `.19` work completed and validation gaps. |
| `IMPLEMENTATION_LOG_v2.1.10.19.md` | This log. |
| `AUDIT_v2.1.10.19.md` | Remaining defects/production acceptance register. |
| `DUPLICATION_AUDIT_v2.1.10.19.md` | Application-wide duplication decisions. |
| `VALIDATION_v2.1.10.19.md` | Static-only validation record. |
| `RELEASE_NOTES_v2.1.10.19.md` | Release notes. |

## Not claimed complete

- No test suite was run, modified, added or removed.
- No Windows/D: drive, CUDA/YOLO training, real sensor or real-flight validation was performed here.
- Actual EXIF/thermal vendor sample round-trip verification requires representative images from the user's cameras. The exporter checks metadata when it runs and refuses to publish an annotated file when checked EXIF/GPS/ICC/XMP values differ.
- The `.pt` file from Run_5.1 is on the user's Windows disk and has not been inspected or changed by this source update.
- This package has not been pushed as a source tree to GitHub.
