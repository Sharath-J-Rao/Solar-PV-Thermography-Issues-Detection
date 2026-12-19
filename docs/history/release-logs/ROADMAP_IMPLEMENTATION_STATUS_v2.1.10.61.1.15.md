# Roadmap implementation status — v2.1.10.61.1.15

## Progress completed

- Rasterio scale/offset applied per selected band to display/inference values.
- Non-finite transformed values excluded from inference validity mask.
- Calibration state remains raw DN unless a validated adapter establishes physical units.

## Still open

See `IMPLEMENTATION_GAPS_v2.1.10.61.1.15.md`. RTX 4090 throughput, Windows CUDA lifecycle, labeled thermal/vision metrics, production large-site acceptance, external MCP host integration and distributed upload acceptance remain unverified.
