# Implementation log — v2.1.10.18

## Scope

Expose the existing raw-image detection ZIP as a user-downloadable artifact and make metadata preservation explicit and verifiable. Preserve the `.17` Make Dataset repairs and all pre-existing model, optimizer, taxonomy, supervision, inference and localization behavior.

## Sequence 1 — byte-preserving image and metadata archive

### `thermoai/export.py`
- Keep the original source image or inference-time anomaly copy as the archive payload; do not decode, overlay, resize, recompress as an image, or re-encode it.
- Store each source image as a raw ZIP member (`ZIP_STORED`). Its embedded EXIF, GPS IFD, TIFF tags, ICC profile and vendor metadata remain in the original file bytes.
- Discover same-basename `.xmp` and `<image-name>.xmp` sidecars under the selected source folder and include them byte-for-byte alongside the image when present. Symlinked, out-of-root and duplicate sidecars are not followed; omissions are disclosed in the manifest.
- Add an explicit metadata-preservation policy and per-image flags to the manifest and annotation sidecar.
- Record SHA-256 for each image and sidecar. Before atomically publishing the ZIP, verify ZIP CRC and recompute SHA-256 over every archived image and XMP member. Reject the export if any byte differs.
- Add a bounded-memory stream hashing helper used for archive-member verification.

## Sequence 2 — Detect & Review download handoff

### `thermoai/ui.py`
- Add a hidden-by-default **Images ZIP** action to the Detect & Review export toolbar.
- Show the action only when the completed inference job returns a valid image ZIP descriptor. The button reports the included image count and its tooltip explains metadata preservation.
- Add a download handler that calls the existing job-scoped API route; it does not construct a filesystem path or accept a path from the browser.
- Reset/hide stale ZIP state at the start of each new inference run.
- Surface packaging failures in the result summary and a warning toast rather than silently omitting the download action.

### Existing backend retained (not rewritten)
- `thermoai/api.py` already creates/registers the ZIP after inference and exposes `/api/v1/detect/{job_id}/export-image-zip` with project-root path validation and a safe Content-Disposition filename.
- The API already chooses the orthomosaic stem for Option 2 and the raw-image folder name for standalone raw-image inference. The visible download name remains `<source-base>.zip`; the internal storage name remains job-unique.
- `thermoai/inference.py` already copies anomalous images byte-for-byte into the managed anomaly folder. This behavior is retained.

## Version/release metadata
- Updated application package version to `2.1.10.18` in the project metadata, app version constant, UI banner, generated Make Dataset YAML banner and Windows launch/install banners.
- Updated `README.md`, `STATUS.md` and `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` with `.17` Make Dataset reliability and `.18` image ZIP behavior.

## Test policy
- No test file was modified, added, removed or executed.

## Exact files changed in this increment

- `thermoai/export.py` — byte-preserving image/XMP packaging, metadata manifest, streaming SHA-256 and archive-member verification.
- `thermoai/ui.py` — visible Images ZIP action, download handler, state reset and completion/error messaging; application banner version.
- `thermoai/__init__.py` — application version constant.
- `thermoai/dataset_builder.py` — generated dataset YAML version banner only; `.17` dataset behavior is retained.
- `pyproject.toml` — package version.
- `Launch_SolarPV_Thermography_AI.bat` and `Launch_Solar_PV_Thermography_Detection_App.bat` — launcher banners/version markers.
- `Install_Training_Components.bat` and `Install_Advanced_Localization_Components.bat` — installer banners/version markers.
- `README.md`, `STATUS.md`, `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` — current release/status documentation.
- `IMPLEMENTATION_LOG_v2.1.10.18.md`, `AUDIT_v2.1.10.18.md`, `VALIDATION_v2.1.10.18.md`, `RELEASE_NOTES_v2.1.10.18.md` — new release records.
- `tests/` — unchanged (18 files; no test execution).
