## v2.1.10.31 — Production audit completion increment

- Added conservative NoData orthomosaic tile skipping (default valid-pixel fraction below 1%) and separate skipped-tile reporting.
- ONNX raw tensor input validates channel count against the loaded model input contract; deployed OBB adapter remains intentionally 3-channel RGB.
- Fixed end-to-end fixed-output `max_det` validation using ONNX output shape metadata.
- Updated the four stale regression test references/assertions and added a three-overlap deduplication regression case. Test modules edited; no test execution.
- Still open: headless inference worker extraction; genuine multimodal input support; target Windows/OneDrive, CUDA/DirectML and real-site acceptance. Photogrammetry deferred; exclusions unchanged.

## v2.1.10.30 — Regression Analysis Report remediation

- Fixed clipped Option 2 polygon persistence (3–16 vertices; non-zero area required).
- Fixed review dirty-state tracking and made reviewed ZIP refresh explicit.
- Added module association fields to detections.csv.
- Refined Windows reparse-tag detection for OneDrive compatibility.
- No tests edited or executed; four reported test regressions remain pending.

## v2.1.10.29 — Webapp & Inference Production Audit

- First audit PDF is the active remediation scope; the separate Regression Analysis Report is next.
- `.29` source changes cover OBB/ONNX correctness, job API/polling, asynchronous reviewed-image ZIP generation, bounded tile/raw batching, CRS performance, photo-registration resource cleanup, non-mutating dataset scan, operational logging and 100-row review-table pagination.
- Open in this audit: full FastAPI bootstrap is still used by inference child workers; this needs a separate headless-runtime refactor. Current YOLO26-OBB remains 41-class/3-channel RGB; multi-modal contracts are future work. Clean Windows/GPU/hosted security acceptance remains external.
- After the Regression Analysis Report is remediated, resume photogrammetry calibration/projection (#15).
- User restrictions: no test execution or edits; Testing Data remains untouched. Excluded items #10, #13, #16, #19 and #21 remain excluded; AI/MCP last.

## v2.1.10.28 consolidated status

- Schema v8 adds reversible soft exclusion; class/OBB edits, review decisions, exclusion and undo remain synchronized with persisted inference results and audit events.
- Reviewed annotated image ZIPs can be regenerated from persisted source-image evidence; TIFF sources produce JPEG annotations with transferable camera metadata checks.
- Global Settings shortcut and independent Testing data folder selector are present.
- Module dimensions use metres with defaults 2.3 m width × 1.1 m height; no pixel/module scale is inferred.
- In v2.1.10.28, source changes for inference lifecycle (#12), ONNX provider handling (#14), Windows preflight (#17) and production path security (#18) are included. External Windows/GPU/security acceptance is still outstanding. Automatic module-footprint association is retained from v2.1.10.27. Photogrammetry calibration (#15) is deferred. Items #10, #13, #16, #19 and #21 are excluded/not required; AI Assistant/provider/MCP work remains deliberately last.

## v2.1.10.28 continuation — applicable partial items

- **12 Inference recovery / Windows lifecycle:** worker startup/import issue fixed; worker attachment failures terminate the untracked child; unexpected worker exits and cancellation are reflected in persistent job state. Windows lifecycle acceptance remains external.
- **14 ONNX providers:** Auto prefers CUDA → DirectML → CPU; explicit CUDA/DirectML requests fall back only to CPU. Requested/selected/active providers and fallback reasons are stored with inference progress. CUDA/DirectML hardware parity remains unverified.
- **17 Windows deployment:** one canonical launcher is retained; launcher and preflight check the selected app root and managed subfolders for links/reparse points, verify required files and version markers, and reject missing/unsafe runtime components. Clean-machine install acceptance remains pending.
- **18 Production security:** common path checks fail closed on inspection errors; backup/restore and support-bundle paths reject links/reparse points and verify opened file identity. Independent security acceptance and hosted scanners remain unverified.
- **Deferred:** PIX4Dmapper/PIX4Dmatic/Metashape camera calibration remains for later. Items #10, #13, #16, #19 and #21 are excluded/not required; AI/MCP remains last.
- **Restrictions:** Testing Data was not accessed; no test file was edited and no test was executed.

---


# Builder Pack v2.1 — implementation register

The Builder Pack v2.1 audit remains the master checklist. The current application remains authoritative for the 41-class taxonomy and existing UX. The Builder Pack's four-class proposal is not adopted. Do not remove or replace working v2.1.10.2+ functionality.

| Work package / requirement | Current state | Notes / next work |
|---|---|---|
| WP-00 bootstrap and app shell | Implemented / partial | Local FastAPI/browser GUI exists; clean-machine validation remains. |
| WP-01 config and persistence | Implemented / partial acceptance | Schema v8; 41-class detections, soft-retirement reconciliation, review history, projects, runs, jobs, datasets, explicit run-dataset lineage, model versions, exports and append-only job events are persisted. Backup/restore is implemented; migration and disaster-recovery acceptance on representative existing databases remains. |
| WP-02 ingestion | Implemented / partial acceptance | v2.1.10.16 validates file paths, metadata, bands, windows, finite sample masks and image pixel limits; tile reads no longer hash the entire source repeatedly. Proprietary sensor decoding and reference validation remain separate. |
| WP-03 sensor adapters | Pending validation | DJI/FLIR/Sentera proprietary radiometric paths require representative samples, vendor reference outputs and licence review. |
| WP-04 native tiles and geometry | Implemented / partial | Tiling, georeferencing and OBB geometry exist; real flight/control-point validation remains. |
| WP-05 annotation and dataset | Implemented / partial | Existing Draw Box action connects to Reviewed Missed Issues through the canonical annotation exporter and dataset builder; Windows GUI field validation remains. |
| WP-06 model and training | Partial | YOLO26-OBB controls/supervision retained; child-process worker and safe cancellation added. Real target GPU run and licensing gate remain. |
| WP-07 inference | Partial | Three modes, raw-image-primary Option 2, ONNX Runtime adapter and v2.1.10.9 isolated inference worker/cancellation exist. Real model/site parity remains. |
| WP-08 radiometry and review | Partial | Review status/notes, class/OBB edits, soft exclusion and undo persist; severity intentionally excluded. Proprietary radiometric validation remains. |
| WP-09 geospatial storage and API | Partial | CRS-aware records, registration and exports exist; full fallback localization and production acceptance remain. |
| WP-10 security and Windows deployment | Implemented / partial acceptance | Loopback Host/Origin checks, baseline response headers and shared symlink-aware containment for Label Inspector, training run paths, prepared virtual datasets and cache cleanup are implemented. Clean-machine Windows install and broad production acceptance remain. |
| WP-11 field validation and release | Pending | Requires actual flight datasets, control/reference coordinates and model-quality acceptance. |

## Current v2.1.10.13 audit update
- Training manifest preflight validates the full canonical 41-class supervision contract before model build.
- Local API Host/Origin safeguards and ordinary-image annotation overview support are implemented.
- Schema v5 records run-dataset lineage and job event history; inference detection upserts preserve review decisions and notes.
- v2.1.10.12 adds worker process identity, rotating logs, support bundles and guarded backup/restore.
- Windows clean-machine validation, malformed-ingestion hardening, vendor radiometric validation, ONNX/provider parity and field accuracy remain open. See `AUDIT_v2.1.10.13.md`.

## Additional requirements
- Training job process isolation: implemented by child-process runner reusing the existing training handler. Actual target Windows/GPU training remains unverified.
- Training cancellation: cooperative stop at Ultralytics callback boundaries; not a force-kill.
- Inference jobs: child-process execution with API supervisor thread, persisted worker state and cooperative cancellation are implemented in v2.1.10.9; production restart/recovery and Windows process-lifecycle acceptance remain pending.
- ONNX Runtime inference: implemented through the existing inference pipeline and OBB decoder; real export/runtime/field parity remains to be tested. CPU provider is baseline; CUDA provider is selected only when available.
- LightGlue/ALIKED optional matching and PyCOLMAP-assisted correspondence verification: implemented in v2.1.10.10 with safe fallback; native Windows/CUDA runtime and real-flight accuracy validation remain pending.
- External production-platform adapter: deferred until the target API and authentication contract are supplied.
- Severity: not required; excluded.

## Fixed product invariants
- 41 classes; model indices 0–40; never replace with Builder Pack's four-class example.
- Raw-image detections are primary in Option 2; orthomosaic detections only fill unmatched issues.
- Existing Draw Box is the only missed-issue annotation interaction.
- Reuse canonical annotation exporter and existing dataset builder; no parallel review exporter.
- Reviewer-derived data is training-only and cannot leak into validation.
- Preserve N/S/M/L/X model variants, all current optimizer choices, both virtual split strategies, folder-level supervision, Negative Samples crop/1024×1024 tiling, three inference modes and existing geospatial export.


## Current v2.1.10.14 update
- Detect & Review accepts optional module length/height profiles in millimetres. A separate multiple-set toggle allows 2–20 named profiles. The toggle remains optional in this transitional release; the final production workflow is intended to make it compulsory.
- Module profiles are validated by the UI and API, persisted in the inference run/job request, returned with completed results, and included in GeoJSON and review CSV/JSON metadata.
- Physical dimension metadata does not itself establish a pixel-to-module scale or identify which module family a detection belongs to. OBB geometry therefore remains sourced from the detector and validated georeferencing; automatic module-footprint association is implemented from supplied georeferenced module polygons; dimensions remain reference metadata and do not fabricate footprints or reshape OBBs.
- Model N/S/M/L/X selections, all seven optimizer choices, 41-class supervision masks, both OBB heads, compatible augmentations, and optimizer-step classifier-state protection are unchanged.


## Current v2.1.10.15 update
- Schema v6 adds `detections.retired_at` and an active-detection index without deleting detection or review-event records.
- Full inference snapshots reconcile stale detections through soft retirement; empty snapshots and duplicate detection IDs are rejected. Returning IDs are reactivated. Retired rows are audit-visible but read-only.
- The default detections API returns active rows; `include_retired=true` includes historical rows. Run lineage includes total/active/retired counts.
- Dataset class-name normalization is centralized in `config.normalize_dataset_class_names`; training and supervision wrap its shared validation errors in their domain-specific exception types.
- Compatible MixUp/CutMix pair checks and source selection now share a mixin. CopyPaste shares source selection but preserves its separate flip-mode behaviour.
- The duplication audit intentionally leaves router-local error adapters, store/API endpoint wrappers, settings/UI-state/negative-sample persistence classes, and the separate PyTorch/ONNX inference adapters distinct because their responsibilities and contracts differ.
- Tests were not run, edited or added.


## Current v2.1.10.17 update
- Ingestion validates supported file type and metadata before hashing, rejects invalid windows/bands, excludes non-finite raster samples, checks complete palette bounds and caps ordinary still-image dimensions. The image cap intentionally does not prohibit large windowed GeoTIFFs.
- Annotation tile reads reuse the inspected asset kind and avoid repeated source-wide SHA-256 calculation on every tile request.
- Filesystem root containment is centralized in `filesystem.resolve_within_root` and applied to Label Inspector, training run directories, prepared virtual-dataset paths and generated-cache cleanup.
- Inference-only dependencies were already separated from training dependencies; `.16` retains that design rather than rebuilding it.
- Two implementation sequences are addressed: ingestion boundary/performance hardening, and path/deployment boundary hardening with existing inference-only profile retained.
- No tests were run, edited or added.


## Current v2.1.10.17 update — Make Dataset reliability

- Make Dataset now reuses the inference asset reader for consistent asset-wide display scaling, embedded palette conversion, and one open raster handle across the tile build.
- It supports one/two/three/four-band raster sources consistently with inference (two-band sources use the same first-band display policy as inference).
- Builds are staged under a unique temporary sibling directory and atomically promoted only after all tiles, labels, YAML and manifest are complete; failed builds remove their staging directory.
- The build manifest and UI report candidate/written/omitted tiles and features without any complete tile.
- Overlap is restricted to the UI-declared 0–80% range, and a 50,000-tile preflight limit prevents accidental oversized builds.
- The 41-class mapping, Hotspot remap list, Coldspot exclusion, independent feature labels and explicit Negative Samples design are unchanged.


## v2.1.10.17 — Make Dataset repair

Status: implemented in source. Make Dataset now shares inference raster conversion, supports palette and two-band input handling, reads the source raster once, stages final datasets transactionally, and bounds/report tile omissions. End-to-end dataset usability remains subject to separate user-side training validation.

## v2.1.10.18 — Image-detection ZIP delivery

Status: implemented in source. Completed inference results with raw-image detections expose an Images ZIP download in Detect & Review. The ZIP is named from the orthomosaic stem (Option 2) or the selected raw-image folder name (standalone mode), contains source-relative original files plus image-pixel OBB JSON and combined CSV/JSON, and preserves embedded metadata byte-for-byte. Matching XMP sidecars are included. SHA-256 member identity and ZIP CRC are checked before publication.


## v2.1.10.19 — first five production integration workstreams

Status: implemented in source and packaged locally; runtime acceptance remains open.

1. Image-detection ZIP: byte-identical originals plus separate OBB-annotated copies, metadata inventories, EXIF/GPS/ICC/XMP value checks and stable raw-frame IDs.
2. Persistence: non-destructive detection reconciliation, failed-asset protection, reviewer-history preservation and source-frame identity lineage.
3. Make Dataset: inference-consistent raster conversion, staged promotion and structural 41-class OBB dataset validation.
4. Review-to-training: opt-in Reviewed Missed Issues input through the existing annotation exporter and virtual dataset builder, with training-only lineage.
5. Duplication: existing shared class parser and augmentation pair-selection consolidation retained; differing runtime adapters left separate.

Additional correction: legacy requests carrying stale `Files/cache/datasets/virtual_merge_.../data.yaml` are normalized to the real dataset parent before worker creation. Restarted legacy jobs repeat normalization. Fresh run-owned virtual merges are built, and cache cleanup protects paths referenced by other retryable jobs.

No tests were run, edited, added or removed. The 18 existing test files are byte-identical to `.18`. See the `.19` implementation log, engineering audit, duplication audit and validation report.

## Remaining acceptance after v2.1.10.19

- Execute the unchanged suite only when authorised by the user.
- Validate on clean Windows/Python environments and real CUDA/Ultralytics runtime.
- Use representative DJI/FLIR/Sentera data for EXIF/XMP/radiometry validation.
- Build a real Make Dataset from a representative GeoTIFF/GeoJSON and train from it.
- Complete end-to-end reviewer-correction training acceptance.
- Verify `.pt`/ONNX numerical parity, localization/control-point accuracy and site-level detection metrics.
- The v2.1.10.19 source tree was published to the GitHub `main` branch on 2026-12-11. Keep subsequent release source synchronized with the repository.


## v2.1.10.20 — filesystem privacy/security and CI security controls

- Backup/restore and support-bundle log collection now reject or skip symbolic links and non-regular managed files; log reads verify the opened file identity and support-bundle output is contained beneath application home.
- CodeQL, high-confidence Bandit, pip-audit (separate inference/imaging, training and localization dependency profiles) and weekly Dependabot workflows are configured. Actual workflow reports remain pending execution.
- AI Review Assistant/Gemini integration is deliberately reserved for the final implementation stage.
- No tests were executed or changed.


## v2.1.10.27 — automatic module association

- A supplied one-polygon-per-module layer is validated for file type, CRS, polygon validity and unique identities. GeoJSON is supported by the base install; Fiona enables Shapefile and GeoPackage.
- Module footprints are reprojected to the orthomosaic CRS, indexed spatially and compared with detection polygons transformed from source raster pixels.
- Associations use overlap coverage and centroid containment. Near-equal candidates remain ambiguous; no nearest-module guess is used.
- Registered raw-image detections inherit the authoritative module ID from their canonical map detection. Pixel-only images do not receive fabricated map coordinates or module IDs.
- Module ID and full association metadata persist in SQLite/job JSON and flow to review CSV/JSON, annotated-image ZIP records and GeoJSON. Class/OBB edits and undo recalculate the relationship.
- Module dimensions default to 2.3 m × 1.1 m and do not synthesize module footprints or alter detector geometry.
- Testing Data and all test files/test execution were left untouched.
