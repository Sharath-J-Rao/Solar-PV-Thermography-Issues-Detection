# Remaining implementation gaps — v2.1.10.61.1.9

## Closed in this progress build

- New training settings use non-deterministic CUDA kernels by default when reproducibility is not explicitly requested.
- Existing saved deterministic preferences are preserved and clearly surfaced in logs/metadata.
- Resume checkpoint deterministic state is reported accurately under pinned Ultralytics 8.4.231.
- Explicit CUDA device metadata uses the selected GPU index.

## Major workstreams still open

1. RTX 4090 benchmark: compare deterministic on/off and AMP on/off while recording steady-state images/sec, epoch time, GPU utilization, VRAM, CPU/RAM and validation quality.
2. Training worker acceptance on supported Windows/CUDA: pause/resume/cancel/crash/API restart/orphan recovery.
3. Profiler-guided dataset decode, augmentation, caching, prefetch and worker tuning on representative real datasets.
4. Co-Pilot account authentication, CSRF, RBAC and hosted tenant isolation.
5. Full Co-Pilot mutation workflow acceptance with live provider and audit events.
6. Official MCP SDK and external host interoperability.
7. Distributed upload storage/leases and multi-node failure handling; current locking is for shared local filesystems.
8. Remaining Windows ACL/reparse-point and import/export/backup filesystem review.
9. Labeled thermal/vision precision/recall and cross-site generalization.
10. Production-size GeoTIFF/COG and geospatial edge/tile correctness.
11. Production monitoring, alerting, backup/restore drills and disaster recovery.
12. Clean Windows installer/update/uninstall and hosted deployment acceptance.

Do not mark hardware, real-dataset, external-host or production-scale acceptance complete based on CPU-only/synthetic checks.
