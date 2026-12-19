# Multidiscipline source audit — v2.1.10.61.1.12

This is an AI-assisted review across separate senior-engineering lenses; it is not a human expert-team sign-off or a claim that external engineers reviewed the code.

## Scope and findings

- **Raster/cache correctness:** identified stale display profiles possible when a raster's content changed without a size/mtime change. Cache identity now includes change time and filesystem device/inode identity.
- **Computer vision/raster accuracy:** invalid palette indices remain invalid rather than being clipped to the first/last LUT colour; malformed palettes fail explicitly.
- **Geospatial performance:** no full-GeoTIFF content hash was added to cache lookup; the identity check uses filesystem metadata to avoid turning each lookup into a multi-gigabyte read.
- **PyTorch/GPU performance:** retains RAM-aware prefetch budgeting for the custom folder-supervision OBB DataLoader and cgroup-aware memory headroom.
- **Cross-platform systems:** cache identity fields use standard stat metadata and tolerate platform-specific device/inode representations.
- **QA:** added a same-size/same-mtime raster rewrite regression and re-ran the focused workflow set.
- **Release engineering:** all ten active application/installer version markers match v2.1.10.61.1.12; ZIP integrity verified.

## Evidence

See `VALIDATION_v2.1.10.61.1.12.md`: 139 focused regression tests and one deployment-preflight unit test passed; all 153 Python source files parsed and compiled.

## Limitations

No RTX 4090 or CUDA runtime is available. The pinned Ultralytics training package and labelled production dataset are not present. Windows filesystem/cache behavior and production-scale rasters remain part of target-machine acceptance. The shared audit interpreter also reports missing ONNX Runtime and an unrelated global moviepy/Pillow dependency conflict.
