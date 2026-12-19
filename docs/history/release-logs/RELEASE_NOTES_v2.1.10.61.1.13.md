# Release notes — v2.1.10.61.1.13

Audit/progress release. Main implementation numbering remains reserved for v2.1.10.62+.

## Rectangular training image-size support

- The custom folder-supervision OBB trainer now passes the configured Ultralytics `imgsz` value through without `int()` coercion.
- Extracted the loader adjustment into `configure_dataloader_prefetch`, a dependency-light helper that can be regression-tested without importing Ultralytics.
- The helper supports scalar and rectangular `[height, width]` image sizes, and leaves zero-worker loaders unchanged.
- Added regression cases for rectangular configuration and zero-worker behavior.

## Retained raster and training guardrails

- Raster display-profile cache keys include change time and filesystem identity to avoid stale profiles after same-size/same-mtime rewrites.
- Palette indices are validated; invalid entries are excluded rather than clipped, and incomplete embedded palettes fail explicitly.
- RAM-aware training prefetch uses native/cgroup-aware memory detection without requiring psutil.

## Validation

141 focused regressions and one deployment-preflight test passed; 153 Python files parsed and compiled; all ten version markers, Compose YAML and ZIP integrity passed. Actual GPU and Windows acceptance remain open.
