# Multidiscipline source audit — v2.1.10.61.1.14

This is an AI-assisted review across separate senior-engineering lenses, not human expert-team sign-off.

## Scope and findings

- **Raster/radiometry:** found that GeoTIFF scale/offset metadata was ignored by display/inference readers. Per-band transforms are now applied to sampled range data and streamed detector windows.
- **Thermal calibration safety:** asset calibration state remains raw DN; scale/offset values are not treated as proof of Celsius or sensor-specific calibration.
- **Computer vision:** ensures multiband images with different scale/offset tags are not stretched from untransformed raw channel values. Palette-index rasters use their strict LUT path and are unaffected.
- **Performance:** identity scale/offset takes a no-copy path; non-identity transformation is windowed and only materializes the current tile/sample window.
- **Training/worker systems:** retains rectangular image-size prefetch support, cgroup-aware RAM detection and independent training/inference worker runtimes.
- **Raster correctness:** retains cache invalidation and palette validity fixes.
- **QA:** added a regression with three differently scaled bands and checked that measurement calibration state remains raw DN.
- **Release engineering:** all ten active version markers match v2.1.10.61.1.14; ZIP integrity checked.

## Validation evidence

See `VALIDATION_v2.1.10.61.1.14.md`: 142 focused regressions plus one deployment-preflight test pass; 153 Python files parse and compile.

## Limitations

No RTX 4090/CUDA runtime, pinned Ultralytics install or labeled production dataset is present. This runtime cannot measure speed or solar-defect precision/recall. Full Windows acceptance, clean deployment, production-sized GeoTIFFs and external MCP host behavior remain open.
