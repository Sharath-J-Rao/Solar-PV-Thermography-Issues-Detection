# Roadmap implementation status — v2.1.10.61.1.9

## Progress completed

- Fixed new-install training default that enabled deterministic CUDA kernels by default.
- Added clear warnings and metadata to identify deterministic CUDA execution and its source.
- Made resume metadata checkpoint-aware; pinned Ultralytics does not permit changing deterministic mode through resume overrides.
- Corrected explicit CUDA GPU index in hardware metadata.

## Still open

See `IMPLEMENTATION_GAPS_v2.1.10.61.1.9.md`. In particular, no actual RTX 4090 benchmark, Windows CUDA process acceptance, labeled solar-defect metrics, real large-site acceptance, official MCP host validation or production multi-node acceptance has been performed.
