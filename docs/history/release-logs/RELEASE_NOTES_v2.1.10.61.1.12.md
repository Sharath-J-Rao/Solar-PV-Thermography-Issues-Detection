# Release notes — v2.1.10.61.1.12

Audit/progress release. Main implementation numbering remains reserved for v2.1.10.62+.

## Raster display-profile cache identity

- Extended the raster display-profile cache key with `st_ctime_ns`, `st_dev` and `st_ino` in addition to path, `st_mtime_ns` and size.
- Rewrites or atomic file replacements now invalidate cached palette and percentile display profiles even when byte size and modification time are preserved.
- Added a regression that rewrites a raster in place, restores its original mtime and verifies that the profile is recomputed from the new pixel values.

## Retained prior progress

- Palette rendering validates finite, integral and in-range colour indices; invalid samples are excluded rather than clipped into a valid endpoint colour.
- Incomplete embedded 256-entry palettes fail explicitly rather than silently falling back to grayscale.
- RAM-aware training prefetch uses cgroup-aware Linux and native Windows/POSIX memory probes; psutil remains optional.

## Validation

139 focused regressions passed; deployment-preflight unit test passed; 153 Python files parsed and compiled; ten active version markers, Compose YAML and archive integrity passed. GPU and production-data acceptance remain open.
