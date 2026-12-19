# Implementation log — v2.1.10.61.1.14

## Item 1 — Apply GeoTIFF band scale/offset to display samples

**Finding:** Rasterio reads raw samples; the inference display path did not apply GeoTIFF per-band scale/offset metadata. For multiband rasters with different metadata, pooled percentile scaling could distort relative channel balance and detector RGB input.

**Changes:** Added `_apply_raster_display_scaling` to apply scale/offset per selected band to profile sample windows and streamed inference windows. The default identity transform returns the original array without a copy. Palette rasters continue using the indexed-LUT path. `inspect_asset` calibration state is unchanged, and raw-DN integer imagery is not promoted to Celsius based solely on tags. Added a three-band regression with independent scale/offset values.
