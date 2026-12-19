# Roadmap implementation status — v2.1.10.61.1.14

## Progress completed

- GeoTIFF per-band scale/offset applied to display and detector-input values, while calibration gates remain conservative.
- Rectangular training image size supported by memory-bounded prefetch.
- Palette indices validated and raster profile cache invalidates on file identity/change metadata.

## Still open

See `IMPLEMENTATION_GAPS_v2.1.10.61.1.14.md`. Actual RTX 4090 throughput, Windows CUDA lifecycle, labeled thermal/vision metrics, production large-site acceptance, external MCP host integration and multi-node upload acceptance remain unverified.
