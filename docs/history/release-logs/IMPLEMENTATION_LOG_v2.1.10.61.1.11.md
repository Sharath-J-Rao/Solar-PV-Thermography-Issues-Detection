# Implementation log — v2.1.10.61.1.11

## Item 1 — Palette index validity

**Finding:** Palette rendering clipped invalid indices to the nearest table boundary. Negative and too-large values could therefore be painted with a real end-of-table colour, and fractional values could be truncated to an unrelated palette entry. Such pixels could also remain marked valid for inference.

**Changes:** Added strict finite/integral/range validation for palette indices. Invalid samples render black and are excluded from the per-pixel validity mask returned by the raster reader. Embedded palette tables must contain all 256 entries; a failed/incomplete table now raises a clear inference error rather than silently drawing the raster as grayscale.

## Item 2 — Training prefetch RAM sizing

**Finding:** The initial RAM-aware prefetch implementation depended on optional `psutil`, which is not declared by the project, and would use a generic fallback on clean installs.

**Changes:** Added native Windows and POSIX memory probes, Linux cgroup v1/v2 headroom detection, optional psutil fallback, list-form image dimension support and conservative low-memory budgeting. Corrected the missing `LOGGER` import in the custom trainer. Added focused regression coverage.
