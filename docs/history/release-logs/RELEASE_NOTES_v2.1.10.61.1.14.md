# Release notes — v2.1.10.61.1.14

Audit/progress release. Main implementation numbering remains reserved for v2.1.10.62+.

## GeoTIFF scale/offset handling for display and inference

- Selected raster bands now apply Rasterio/GDAL scale and offset metadata before the shared display percentile range is calculated and before tile values are converted into detector RGB input.
- Default scale=1 / offset=0 bands retain the no-copy path.
- The transform is applied per selected band, so multiband imagery with distinct scale/offset metadata does not have its channel balance distorted by raw-DN stretching.
- Palette-index rasters remain on the embedded-LUT path.
- Calibration state remains `raw_dn` for integer rasters unless a validated sensor-specific adapter establishes physical units. Scale/offset tags alone do not prove Celsius calibration.
- Added a regression using three bands with different scales and offsets and verifies the read values while retaining `raw_dn` inspection state.

## Retained progress

- Rectangular `imgsz` and RAM-aware prefetch support for custom OBB training.
- Strict palette index validity and explicit incomplete-LUT errors.
- Raster profile cache invalidation using file change-time and identity.

## Validation

142 focused regressions plus one deployment-preflight test passed; 153 Python files parsed and compiled; all ten version markers, Compose YAML and ZIP integrity passed. RTX 4090 and real-site metrics remain unverified.
