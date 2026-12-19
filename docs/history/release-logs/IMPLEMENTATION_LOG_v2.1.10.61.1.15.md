# Implementation log — v2.1.10.61.1.15

## Item 1 — Invalidate non-finite scaled pixels

**Finding:** Per-band GeoTIFF scale/offset values are now applied in float32 for display/inference. Although metadata values are checked for finiteness, finite values can overflow when multiplied by high-magnitude raw samples. `_to_rgb_uint8` blacks out non-finite channels, but the raster reader's separate validity mask could still count those pixels as valid for nodata skip/quality fractions.

**Changes:** After scale/offset, streamed raster windows now intersect validity with `np.isfinite(values)`. The scaling operation suppresses expected floating overflow warnings; the resulting infinite samples remain invalid. Added an overflow regression. Calibration-state reporting remains raw DN.
