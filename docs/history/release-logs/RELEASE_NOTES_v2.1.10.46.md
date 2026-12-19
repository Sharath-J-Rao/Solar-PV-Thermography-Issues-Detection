# SolarPV v2.1.10.46 — bounded inference readers and shared raster rendering

## Included
- Configurable bounded inference reader pool (1–4 threads) with persistent thread-owned Rasterio/Pillow handles and bounded prefetch (up to four batches).
- Deterministic tile ordering retained before inference; reader contexts are closed on completion, cancellation or producer error.
- Shared raster display helper for color-table/palette expansion, GDAL alpha/validity masks and asset-wide contrast.
- API thumbnails, native XYZ tiles and annotation overview render through the same helper.
- Historical release logs archived under `docs/history/release-logs/`; Docker context excludes those logs.
- Updated active version metadata and added focused regression cases.

## Compatibility and safety
- No detector class map or training-label changes.
- No severity scoring or automation.
- No multi-band model support is claimed; detector remains 3-channel uint8.
- TensorRT remains optional and not installed by default.
- Desktop remains default; hosted is opt-in.

## Validation statement
No pytest command was run. Test files were updated as requested, but this release is not application-test-certified. ZIP CRC and SHA-256 checks establish archive integrity only.
