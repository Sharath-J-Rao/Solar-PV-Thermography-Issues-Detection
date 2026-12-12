# Solar PV Thermography Detection App v2.1.10.27

**Current release: v2.1.10.27** (Python >= 3.10, Windows-first launchers, loopback-only API)

This release continues from the recovered and verified `SolarPV_v2.1.10.26.zip` source. It preserves the existing training, inference, review, export and 41-class taxonomy workflows. The default physical module profile is **2.3 m width × 1.1 m height**.

## v2.1.10.27 — automatic PV-module association

- Accept an individual-module polygon vector layer (GeoJSON by default; Shapefile and GeoPackage through the optional Fiona installer).
- Validate the source file, polygon geometries, unique module identities and source CRS before inference. Reproject module polygons into each orthomosaic CRS and index them spatially.
- Transform each georeferenced OBB from orthomosaic pixels into map coordinates and associate it by detection-area coverage and centroid containment. Near-tied overlaps remain ambiguous; no module identity is guessed.
- In Option 2, raw-image detections inherit the module identity only from their canonical, successfully registered map detection. Unregistered raw detections remain in pixel space and unassociated.
- Persist `module_id` and full association provenance in SQLite and the saved inference result. Recalculate associations after reviewer OBB edits and undo. Include module identity and overlap/status in Detect & Review, CSV/JSON, image ZIP records and GeoJSON properties.
- Module dimensions remain **2.3 m × 1.1 m** by default and are reference metadata only; they never fabricate footprints or distort detector OBBs.
- Module association is optional. If the vector layer becomes unavailable or cannot be transformed after preflight, valid detector results are retained and the association is recorded as an error instead of failing the inference job.

## v2.1.10.26 — lifecycle, ONNX runtime, calibration, deployment and security hardening

- **Inference/training lifecycle:** child workers use separate process groups/sessions; restart recovery preserves a worker only when its recorded OS process-creation identity still matches. PID-only legacy records are conservatively marked interrupted. Inference workers remove their cancellation marker after finalization.
- **ONNX providers:** Global Settings provider selection is now connected to `.onnx` inference. CPU, CUDA, DirectML (`DmlExecutionProvider`) and `auto` selection are supported, with an explicit CPU fallback and a diagnostics endpoint. DirectML is an optional Windows runtime installed with `Install_ONNX_DirectML_Components.bat`.
- **Provider parity:** `onnx_provider_parity.py` compares raw model outputs across installed providers on one deterministic input tensor and refuses to report success unless at least two providers actually ran. This is a numerical preflight, not proof of detection or site-level parity.
- **Camera calibration/localization:** calibration paths are scanned without following symlinks; CRS definitions and geographic coordinate ranges are validated; coordinate transformations fail on invalid coordinates; image-feature geometric checks remain mandatory before georeferencing is accepted.
- **Deployment preflight:** launchers now run a repeatable preflight for Python/package version consistency, dependency health, imports, writable data folders, SQLite, the canonical 41-class taxonomy and ONNX provider availability. The runtime dependency marker is advanced to revision 3.
- **Security acceptance:** added regression coverage for linked backup/restore files, linked support-bundle logs/cache paths and unsafe ZIP paths; the security workflow now runs these regression tests plus CodeQL, Bandit and pip-audit profiles.

## Validation boundary

The full local regression suite passed (see `VALIDATION_v2.1.10.26.md`). This build environment does not have ONNX Runtime, Ultralytics, NVIDIA CUDA or DirectML installed, and it is not Windows. Therefore real accelerator parity, DirectML hardware, clean-machine Windows install/recovery, vendor-camera calibration and GitHub scanner execution are **not claimed as passed**. The Windows preflight and DirectML audit are configured in CI but require a GitHub workflow run.

GitHub publication item 21 is excluded from this batch at the user's direction. AI Assistant, AI-controlled training/inference and MCP remain deferred until the end.

See `IMPLEMENTATION_LOG_v2.1.10.27.md`, `AUDIT_v2.1.10.27.md` and `VALIDATION_v2.1.10.27.md` for this release, and the corresponding `.26` files for the preceding lifecycle/security increment.

## v2.1.10.12 — operational recovery and support diagnostics

- Add OS process-start identity to training and inference workers so restart recovery can distinguish the original live worker from a recycled PID. Legacy jobs without an identity retain the previous PID-only recovery behaviour for backwards compatibility.
- Make worker attachment race-safe: a fast child process can update or finish its job before the parent persists the Popen metadata; the parent now merges process metadata without regressing a terminal state.
- Add bounded rotating JSON application logs and a downloadable privacy-filtered support bundle with runtime/dependency metadata, SQLite integrity/schema diagnostics, recent job phase summaries and redacted log tails.
- Harden backup/restore: serialize in-process writes during restore, stream ZIP member hashes without loading large database files into memory, reject encrypted/oversized entries, use URI-safe SQLite paths, and remove failed-restore WAL/SHM sidecars before rollback.
- Keep backup scope explicit: the application database and small app configuration are included; source imagery, datasets, weights and exported deliverables remain external and require separate backup.
- No tests were run, added, removed or edited in this increment, as requested. Static source compilation and packaging checks are recorded separately.

## v2.1.10.13 — durable detection persistence and lineage

- Advance the SQLite schema to v5 with explicit `run_datasets` links and append-only `job_events` history.
- Backfill existing training-run dataset relationships from the model registry and create baseline lifecycle snapshots for existing jobs.
- Persist job state, phase, progress summaries and status transitions as bounded chronological events, with a read API for job history.
- Expose project run-dataset records, run lineage and persisted detections through the same SQLite-backed API used by the GUI.
- Make inference detection persistence idempotent: existing detection identifiers are upserted only within their originating run, while reviewer decisions and non-empty review notes are retained. Detection identifiers already owned by another run are rejected.
- Validate the 41-class model-index range, confidence bounds and finite four-corner OBB geometry before persistence. Preserve coordinate-space, CRS, transform, source type and registration provenance.
- Carry forward v2.1.10.12 operational recovery, process-start identity, rotating logs, support bundles and guarded backup/restore.

**Validation boundary:** the automated test suite was not run, edited or expanded for this increment, as instructed. See `VALIDATION_v2.1.10.13.md`.


## v2.1.10.11 — production hardening and regression correction

- Validate the automatic folder-supervision manifest before model construction or worker startup: schema version, the canonical 41-class order, group references, unique class indices, valid mask ranges and optional class-name/mask consistency are enforced.
- Annotation workspace overview previews now support ordinary JPEG/PNG/BMP/WebP assets as well as GeoTIFF rasters.
- Harden the loopback API against Host-header rebinding and cross-origin browser writes; add `nosniff`, frame-denial, no-referrer and no-store response headers. The launcher continues to bind only to `127.0.0.1`.
- Correct obsolete launcher and invalid training-fixture tests; add regression coverage for malformed supervision data, protected trainer arguments, image overviews and local API security.
- Add GitHub Actions coverage for Python 3.10/3.12 and Windows/Python 3.10, dependency consistency, compilation and the pinned YOLO26-OBB runtime contract.
- This release does not claim zero defects or production certification. Real Windows/CUDA training, native optional localization, representative DJI/FLIR/Sentera radiometric validation, backup/restore acceptance, and flight/site accuracy remain open gates. See the v2.1.10.11 audit and validation reports.

## v2.1.10.3 — Persistent production workflow records

- Train → Negative Samples now includes a crop editor for any supported source image. Select a clean rectangle from a mixed image; only the rectangle is saved as a new background image. The source image and its existing defect annotations are not modified.
- Georeferenced TIFF/GeoTIFF sources are automatically recognized as orthomosaics. The selected region is read as raster windows and split into standalone 1024×1024 TIFF tiles by default (10% overlap), with configurable tile dimensions and overlap. Each tile retains its raster CRS and affine transform.
- Ordinary images produce one lossless PNG crop by default. Optional manual tiling is available for large images that are not georeferenced.
- Each saved crop/tile is automatically registered in the shared Negative Samples pool. During training preparation, the existing explicit-negative path assigns empty OBB labels and activates all 41 classes as negatives.
- A complete background-only folder can still be registered separately, but mixed folders must use the crop editor instead.

Raw thermal images are processed one full image at a time without tiling. Images with accepted detections are copied to a sibling folder named `images detected with anomaly`; source images remain unchanged. Orthomosaic GeoTIFF inference continues to use overlapping 640×512 (or configured) tiles.


## v2.1.9.8 inference and label-boundary update

- Orthomosaic: overlapping windows are sent through bounded GPU tile batches, then OBB coordinates are restored and cross-tile duplicates merged.
- Raw images: each image is processed whole, with no tiling. CPU loading of the next batch overlaps the current GPU batch. Detected images are copied to the sibling `images detected with anomaly` folder.
- Out-of-image OBB rule: if any of the four corners falls outside the source image, the entire annotation is discarded. No partial box is fitted or clamped.
- Automatic negatives are disabled for ordinary dataset/annotation exports. Only explicitly registered Train → Negative Samples are used as background training examples.
- Raw folder enumeration skips symlinks and paths outside the selected folder; anomaly outputs are constrained to the expected sibling folder and manifest-owned cleanup.


### ONNX export and inference (v2.1.10.9)
Use Model training → Export trained model to ONNX. Select an existing `.pt` checkpoint and an output folder. The export writes an ONNX model plus a `.onnx.metadata.json` sidecar containing the OBB task, 41-class map, input size and SHA-256 checksums. Detect & Review accepts either the original `.pt` checkpoint or a validated `.onnx` export. ONNX inference uses ONNX Runtime with CUDA when a compatible CUDA provider is installed and CPU fallback otherwise. Real `.pt`/`.onnx` parity on representative site images remains a required acceptance check.


## Annotation boundary behaviour
The application rejects the complete oriented box if any of its four source-image corners lies outside the image. Annotation corner-resizing does not clamp a partial issue back onto the edge. Orthomosaic tile predictions that extend into artificial padding are also discarded as complete boxes.

ONNX export is available from Model training → Export trained model to ONNX. As of v2.1.10.9, Detect & Review accepts validated `.onnx` files as well as `.pt` checkpoints.


## v2.1.9.8 GeoJSON inference export

Detect & Review now includes a **GeoJSON** export action. It downloads a standard WGS84 FeatureCollection with one polygon feature per georeferenced orthomosaic detection. Properties include the canonical class ID/name, confidence, review status, and source image filename. Raw-image detections remain image-pixel results and are not misrepresented as geographic features.


## v2.1.9.9 — YOLO26-M-OBB and folder-level partial supervision

- Historical v2.1.9.9 state: training was temporarily fixed to YOLO26-M-OBB. v2.1.10.1 restored selectable N/S/M/L/X variants with M as the default.
- The Train workspace derives each source dataset folder's active classes automatically from the union of its labelled YOLO classes. Every image/tile in that folder shares the same supervision mask. Classes absent from that folder's union remain unknown, not negative.
- An optional `known_absent_classes` entry in a source folder's `data.yaml` can add explicitly verified absences, e.g. defect classes known to be physically impossible for that folder's technology. This is a folder-level override, not an image-by-image task. If omitted, supervision is derived automatically.
  Example: `known_absent_classes: [diode_failure, module_reverse_polarity]`. Use canonical class names (or configured display names, model indices or stable class IDs); never add a class here unless its absence is verified throughout that source folder.
- Registered Train → Negative Samples activate all 41 classes as negatives. Ordinary empty or missing YOLO labels remain excluded.
- The YOLO26 OBB classification BCE uses each image’s inherited folder-level known-class mask for both one-to-many and one-to-one E2E heads. Validation excludes predictions for classes unknown to that source folder. Optimizer row and EMA protection is applied at optimizer-step scope, including gradient accumulation and cross-rank active-class union. The optimizer remains selectable; Auto follows the pinned Ultralytics selection logic.
- Mosaic, MixUp, CutMix and MixUp-mode Copy-Paste select sources only from identical supervision-mask groups. Incompatible or undersized groups skip that particular mixed augmentation rather than combining different masks.
- Important annotation rule: when a class is in a folder's active union, all instances of that class throughout that folder must be annotated. Classes not in the folder's union can remain unlabelled/unknown.
- Make Dataset has an **off-by-default** toggle that maps Suspected Soiling, Dirt, Vegetation, Single Cell Hotspot, Multicell Hotspot, Shadow, Suspected Hotspot, Cracked Modules, Shade Induced Hotspot and Junction Box Hot to the existing Hotspot class. Coldspot is excluded. Original source labels are retained in `export_manifest.json`; no extra class is created.
- Native orthomosaic GSD is recorded in `export_manifest.json` in metres per pixel when the CRS supports it. Tiles are not spatially resampled or GSD-normalized; source pixel data and tile georeferencing are preserved.
- Production inference remains automatic: it does not ask for class masks, per-image supervision labels or manual class selections. The folder masks are training/validation supervision metadata only.

The new custom training path is pinned to `ultralytics==8.4.231`. This source package has not been run through a Windows GPU training session here; use a short sanity run before a long production training job. No automated tests were written, modified or executed for this increment.



## v2.1.10.1 — selectable training configuration and virtual splits

- Model variants N/S/M/L/X are selectable for each training run; M is the default.
- Optimizer choices restored to Auto, SGD, Adam, AdamW, NAdam, RAdam and RMSProp. Auto lets the pinned Ultralytics version choose the concrete optimizer and learning rate from estimated iterations. Resuming from a checkpoint restores the checkpoint's optimizer state and settings.
- The virtual dataset preparation screen offers Image-level and Source-folder holdout splitting. The chosen method is retained in the dataset manifest and training metadata.
- Source-folder holdout assigns complete dataset folders to train or validation and keeps every active folder class represented in at least one training folder. It also keeps registered negative samples from the same source folder together.
- The Train screen blocks a training start when the split selector has been changed since the last dataset preparation; scan again to regenerate the virtual split.
- Existing folder-level partial-class supervision continues to work with either split strategy and all selectable YOLO26-OBB scales.

## v2.1.10.0 — image-primary Option 2 inference

- Option 2 always runs both full-frame raw thermal inference and overlapping orthomosaic-tile inference. It no longer skips raw images when the orthomosaic produces detections.
- Raw-image detections are authoritative. When a raw frame is confidently registered to the georeferenced orthomosaic, its detection polygons are transformed into orthomosaic pixels and placed in the single **Option 2 primary map** result. Matching orthomosaic detections are suppressed; only unmatched orthomosaic vectors remain as gap-fill.
- Unregistered detections, and detections whose mapped footprint falls mostly outside the orthomosaic, remain in their original image-pixel coordinates. They are not exported as map features. The app does not invent a geographic location when registration is uncertain.
- The optional camera-position export input accepts common DJI Terra POS CSV/TXT, PIX4D calibrated external camera-parameter TXT, OpenDroneMap `geo.txt`, selected Metashape XML camera-reference positions, and image XMP/EXIF GPS metadata. These positions guide the registration search; image features still have to validate the transform. A projected-coordinate CRS override is available when an export does not state its CRS.
- When no usable camera positions are available, or the local search fails, Option 2 uses a bounded whole-orthomosaic overview followed by a smaller high-resolution refinement window. Overview feature descriptors are cached during the run.
- GeoJSON and review CSV/JSON preserve the source distinction between raw-image detections and orthomosaic gap-fill vectors. The primary map layer is the only editable/exported copy of successfully mapped raw detections; separate raw-image result layers are retained only for clean frames and detections that could not be mapped.

**Registration limitation:** this increment does not perform full camera-ray projection from internal lens calibration, camera orientation and a DSM/DTM. POS/calibration exports are position hints for feature matching, not a substitute for a verified camera model. If feature matching does not meet the geometric acceptance checks, image detections stay in image pixels. See `RELEASE_NOTES_v2.1.10.0.md` for accepted input scope and verification limits.


## v2.1.10.10 — advanced image localization

The existing position-guided and coarse-to-fine raw-frame registration path is retained. Matching now follows an ordered fallback chain:

1. **OpenCV SIFT** with reciprocal Lowe-ratio matching and the existing strict RANSAC/coverage gates.
2. **LightGlue + ALIKED**, when the optional learned-feature package and PyTorch are installed. The implementation uses CUDA when PyTorch reports it available and otherwise runs on CPU.
3. **PyCOLMAP two-view geometry verification**, when PyCOLMAP is installed and its runtime API is compatible. It filters candidate point correspondences; the final raw-image-to-orthomosaic homography is independently estimated and must pass the same pixel coverage and reprojection checks.

Run `Install_Advanced_Localization_Components.bat` to install the optional components into the app's existing private environment. This is separate from the base and training installers. If optional components are absent or fail to initialize, the app safely continues with the available earlier matcher(s).

**Geographic-coordinate safeguard:** camera positions are search hints, not a geographic transform. A registration is eligible for map coordinates only when a validated image-to-pixel transform is computed directly against the CRS-verified georeferenced orthomosaic. A relative PyCOLMAP reconstruction or triangulation by itself is never accepted as a geographic result. Unregistered raw detections remain in image-pixel coordinates.

**Validation boundary:** optional LightGlue/ALIKED and PyCOLMAP packages are not installed in the build environment; their real Windows/CUDA integration must be verified on a machine with those packages. The test suite covers fallback selection, homography quality gates and safe handling when optional stages are unavailable. No site-level positional accuracy or survey-grade guarantee is claimed.


## v2.1.10.14 — module-dimension context and export lineage

- Add an optional Detect & Review setting to capture photovoltaic module length and height in millimetres before an inference run. This remains optional during the transition period; the final production workflow is intended to require it.
- Add a separate “Multiple module dimension sets” checkbox. When enabled, users can enter and name multiple module families (up to 20), add/remove sets, and retain the values in the app's persistent UI settings.
- Validate module dimension values and unique set names before a persistent inference job is created. Invalid, incomplete or contradictory dimension requests are rejected by the API as well as the browser.
- Persist the dimension-set configuration in the inference run/job request, completed result, each result asset, and export registry metadata.
- Include the selected module dimension context in GeoJSON feature properties and review CSV/JSON output.
- Do not distort model-predicted OBB polygons to fit a nominal module rectangle. The actual detection geometry remains the detector's source-pixel geometry; georeferenced geometry continues to use the source GeoTIFF affine transform. A module dimension alone is not a pixel-to-module calibration and must not be used to invent a scale or reshape a defect box.
- Preserve the 41-class taxonomy, YOLO26-OBB dual-head supervision, all N/S/M/L/X model choices and all seven optimizer choices.

**Validation boundary:** tests were not run, edited, added or removed. Static source checks and ZIP integrity checks are reported separately. Physical-scale accuracy and the use of module dimensions to fit individual module footprints require an independently validated image-to-module scale and are not claimed by this increment.


## v2.1.10.15 — detection reconciliation and duplication consolidation

- Add schema v6 soft-retirement for stale inference detections while retaining their review history. Empty snapshots and duplicate detection IDs are rejected.
- Active detections remain the default view; retired rows are audit-visible and read-only.
- Centralize dataset class-name normalization and compatible pairwise augmentation source selection. CopyPaste flip mode remains unchanged.
- Keep all existing model sizes, optimizers, 41-class supervision, `.pt`/ONNX backends, module dimensions and localization features.
- Tests were not run, edited or added. See `VALIDATION_v2.1.10.15.md` and `AUDIT_v2.1.10.15.md`.


## v2.1.10.16 — ingestion boundaries and deployment path safety

- Asset inspection now resolves the source file and validates supported format, dimensions, raster band count, geotransform and still-image pixel limits before calculating its SHA-256 digest. The still-image pixel cap does not constrain windowed GeoTIFF workflows.
- Raster window reads validate integer offsets/dimensions and band selection, and mark non-finite numeric samples invalid. Palette reads validate band bounds and require a complete 256-entry palette.
- Image window reads enforce the configured pixel limit and preserve grayscale numeric values and alpha validity.
- Annotation tile rendering passes the asset kind already returned by inspection. It no longer re-inspects and re-hashes the entire source on every tile request; large orthomosaic tile rendering avoids repeated full-file I/O.
- A shared symlink-aware filesystem containment helper is used by Label Inspector dataset paths, configured training run folders, prepared virtual-dataset YAMLs and generated-cache cleanup.
- The inference-only installation profile was already implemented and is retained: ONNX Runtime belongs to the inference extra, while PyTorch, ONNX export and pinned Ultralytics remain in the separate training extra. No duplicate deployment installer was introduced.
- No tests were run, edited or added. See `IMPLEMENTATION_LOG_v2.1.10.16.md`, `AUDIT_v2.1.10.16.md` and `VALIDATION_v2.1.10.16.md`.


## v2.1.10.17 — Make Dataset reliability

- Make Dataset uses the same asset-wide raster display conversion as inference. A tile no longer derives an independent contrast stretch; palette-indexed rasters use their embedded color table, and two-band inputs follow the shared first-band display policy.
- The source raster reader remains open across tile generation rather than re-inspecting/re-opening and hashing the whole source for each tile.
- Dataset generation is staged and published only after images, OBB labels, YAML and manifests are complete. Failed builds clean their staging output instead of leaving a partial final dataset folder.
- Tile preflight reports candidate omissions and issue features without a complete tile. UI, API and builder overlap limits are aligned, with a hard cap on planned tile count.
- Existing 41-class labels and optional Hotspot remapping (ten designated source classes; Coldspot excluded) remain unchanged.

## v2.1.10.18 — downloadable image-detection ZIP and metadata preservation

- Expose the existing per-image detection ZIP through a visible Detect & Review **Images ZIP** download action after a completed run. The button reports the number of included original images.
- ZIP naming follows the source: the orthomosaic base name for Option 2, or the selected raw-image folder name for standalone raw-image inference.
- Original image files are copied into the archive without decoding or re-encoding and are stored without ZIP compression. Embedded EXIF/GPS, TIFF tags, ICC profiles and vendor metadata remain byte-for-byte intact.
- Same-basename XMP sidecars are included when present, to retain separate camera/GPS metadata used by some capture workflows.
- The archive contains per-image OBB JSON sidecars, combined detections JSON/CSV and a manifest in source-image pixel coordinates. Original image paths are preserved relative to the selected images folder.
- The ZIP writer verifies every archived image and XMP sidecar with SHA-256 and checks the ZIP CRC before publishing the file.
- The source export API and persistent export registration remain the existing server-side implementation; this increment adds the missing UI download handoff and byte-integrity guarantees.

**Metadata boundary:** exact byte preservation guarantees that metadata embedded in the source file is retained. Matching XMP sidecars are included. Unrelated sidecar formats are not automatically copied.

**Test policy:** no test files were touched and no tests were executed for v2.1.10.18. Static syntax/configuration checks and ZIP integrity checks are recorded in `VALIDATION_v2.1.10.18.md`.


## v2.1.10.19 — production integration and training cache recovery

- The Detect & Review Images ZIP contains byte-identical originals and separate OBB-annotated copies with class/confidence/review labels. Embedded EXIF/GPS, ICC and XMP values are checked for the rendered copies; source TIFF-specific tag/container metadata is included in a metadata inventory.
- Raw-image source-frame IDs survive mapping and map deduplication through aliases.
- Inference persistence soft-retires stale detections and protects prior detections for failed assets; review history is not deleted.
- Make Dataset uses inference-consistent, asset-wide raster conversion and validates staged tiles, 41-class YAML and OBB labels before promotion.
- Reviewed Missed Issues can be included as training-only samples using the existing annotation and dataset-builder pipeline.
- Legacy temporary `virtual_merge_.../data.yaml` training requests are normalized to the real dataset parent before worker launch; restart recovery repeats the check. A fresh per-run virtual dataset is built and referenced caches are protected during cleanup.
- See `IMPLEMENTATION_LOG_v2.1.10.19.md`, `AUDIT_v2.1.10.19.md`, `DUPLICATION_AUDIT_v2.1.10.19.md` and `VALIDATION_v2.1.10.19.md`.

**Validation:** static syntax/JSON/UI checks only. No tests were run, edited, added or removed. Windows/GPU, real image metadata, dataset build, sensor and field acceptance remain outstanding.

## v2.1.10.20 — security boundary and automated scanning

- Backup/restore now rejects symbolic links and non-regular managed database/configuration files instead of reading or copying their targets.
- Support-bundle collection ignores linked log directories/files, verifies the opened file identity before reading, and keeps bundle output within the selected application folder.
- Added scheduled CodeQL and high-confidence Bandit analysis, pip-audit coverage for the inference/imaging, training and localization dependency profiles, and weekly Dependabot updates.
- The existing v2.1.10.2+ product workflow, 41-class taxonomy, inference priority rules and model/training architecture are unchanged.
- No tests were run or modified in this increment. See `IMPLEMENTATION_LOG_v2.1.10.20.md`, `AUDIT_v2.1.10.20.md` and `VALIDATION_v2.1.10.20.md`.

Current release: **v2.1.10.27**.
