# Release notes — v2.1.10.61.1.15

Audit/progress release. Main implementation numbering remains reserved for v2.1.10.62+.

## Scale/offset overflow validity

- After applying per-band GeoTIFF scale/offset metadata, the inference reader now intersects the source nodata mask with finite transformed values.
- Extreme but finite metadata that overflows float32 is blacked out by rendering and excluded from valid-pixel counts/nodata-skip fractions.
- The scale/offset display transform remains separate from sensor calibration; source integer rasters retain `raw_dn` state unless a validated sensor adapter proves units.
- Added a synthetic regression with very large scale metadata to verify overflow samples are all invalid.

## Retained progress

- Per-band scale/offset applied to multiband display and detector input.
- Rectangular OBB training `imgsz` with RAM-aware prefetch.
- Strict palette validity and display-profile cache invalidation.

## Validation

143 focused regressions and one deployment-preflight test passed; 153 Python files parsed and compiled; all ten version markers, Compose YAML and ZIP integrity passed. No 4090 benchmark or real-site accuracy claim is made.
