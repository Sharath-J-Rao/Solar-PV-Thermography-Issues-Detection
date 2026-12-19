# Implementation log — v2.1.10.61.1.12

## Item 1 — Raster display-profile cache invalidation

**Finding:** `_cached_raster_display_profile` used only path, `st_mtime_ns` and byte size. An in-place raster rewrite followed by restoration of the original modification timestamp and unchanged file size could reuse stale contrast endpoints or palette values.

**Changes:** Add change-time (`st_ctime_ns`), device ID and inode/file identity to the cache key. This detects ordinary in-place modifications and atomic replacement across supported filesystems without hashing the entire multi-gigabyte raster on every cache lookup. Added a regression that preserves size and mtime while changing pixel data and asserts the profile shifts accordingly.

## Retained corrections

- Strict palette-index validation and explicit incomplete-palette failure.
- Native/cgroup-aware RAM probes and memory-bounded training prefetch for the custom OBB trainer.
