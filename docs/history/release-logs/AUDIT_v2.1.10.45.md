# Source audit snapshot — v2.1.10.45

| Area | Source status | Evidence / qualification |
|---|---|---|
| Detect & Review pagination | Implemented | UI requests bounded pages and summary facets; export walks cursor pages. |
| Lightweight job results / DB detections | Implemented | SQLite detection queries and compact job summaries; evidence sidecars backed up/restored. |
| Native-resolution XYZ viewer | Implemented | Run-linked raster tile metadata and PNG tile endpoint; UI canvas viewer. |
| Independent inference service | Partial | `InferenceExecutionService` is wired; worker runtime still uses API module to construct a headless host. |
| Windows worker lifecycle | Source safeguards present; acceptance pending | Restart/duplicate-dispatch/graceful shutdown paths exist; actual Windows acceptance not performed. |
| Camera-pose-weighted Geo-NMS | Implemented with metadata gate | Explicit off-nadir metadata only; missing/ambiguous metadata falls back to legacy ordering. |
| Distinct-frame consensus | Implemented | Unique source-frame identity and configurable distinct-frame threshold. |
| Hard-negative mining | Implemented | Explicit reviewer exclusions only; technology-separated output and manifest. |
| Thermal contrast normalization | Implemented | Shared profile; legacy percentile remains default. |
| API/UI/store modularization | Pending | Large monolithic modules remain. Static checks now cover selected typed leaf modules only. |
| Outer-edge float tolerance | Implemented | 0.5 px correction only at actual outer raster edges; internal seams remain strict. |
| ONNX class validation | Implemented | Adapter validates on load and passes `class_map_validated` to decoder. |
| Annotation reader reuse | Implemented in .45 | Up to four independent reader workers; one reader reused per worker chunk. |
| Inference reader pool | Pending | Inference still has one bounded producer thread. |
| Hosted Label Inspector path jail | Hardened in .45 | Relative `root` is rejected; absolute root must be inside hosted data root. |
| Multi-band model architecture | Not implemented | No `ModalityConfig`/multi-channel model contract; current model input remains 3-channel. |
| Hosted Docker baseline | Added in .45 | Non-root CPU container and Compose configuration; target-environment deployment not validated. |
| TensorRT | Deferred / optional | Not installed by default. |
| PIX4D/Metashape calibrated projection | Deferred | Calibrated ray–DSM projection and metadata ingestion remain future work. |
| MCP Co-Pilot / AI-controlled training | Planned | Separate roadmap items, not implemented. |

No test suite was run or modified for this release.
