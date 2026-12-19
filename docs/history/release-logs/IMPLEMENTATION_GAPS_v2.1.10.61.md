# Implementation gaps — v2.1.10.61

## Closed or improved in this release

- **Training telemetry overhead:** Per-batch GPU-to-CPU loss reads and per-batch `fsync` have been removed from the hot path. Dashboard telemetry is throttled to 1.5 seconds and refreshed at epoch end.
- **CUDA data-loader defaults:** `AutoWorkers` is enabled by default. CUDA runs select 2–8 workers based on logical CPU count, capped at 4 on Windows; CPU-only runs preserve their configured worker count. Manual worker values remain available by disabling AutoWorkers.
- **Training diagnostics:** Run metadata captures the resolved device, PyTorch/CUDA versions, detected GPU details, AMP, effective workers, cache, and deterministic settings.
- **Previous v2.1.10.60 work remains:** cooperative pause/resume, per-batch dashboard snapshots, bounded Co-Pilot history, package/MCP installation persistence, and current UI selection inheritance.

## Still pending or only partially validated

- **RTX 4090 performance acceptance:** The source-level bottlenecks above are corrected, but this environment has CPU-only PyTorch and no Ultralytics package. A real benchmark on the target 4090, with GPU utilization, VRAM, batch time, data-loader time, and dataset/cache details, remains mandatory before claiming the slowdown is fully resolved.
- Autonomous application source-code editing remains intentionally unsupported; code changes use a separate reviewed workflow.
- Detection add/reclassify/exclude and other state-changing Co-Pilot actions need broader live-provider, UI-approval, and end-to-end integration testing.
- MCP initialize/capabilities/tools/call and permission-aware host workflows need testing with installed SDKs and supported real clients.
- Full API modularization and independent API/inference/training lifecycles remain incomplete; health checks, crash recovery, deadlines, restart-safe cancellation, and independent startup validation remain.
- Production queue/broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenant isolation, and hosted monitoring remain incomplete.
- Raster concurrency/multiband qualification, resumable upload/recovery/quotas, geospatial edge/tile acceptance, directory-index scale testing, Geo-NMS/camera-pose validation, multi-view consensus, hard-negative retraining evaluation, thermal/radiometric normalization, representative accuracy benchmarks, and review/map/report completion remain partial or pending.
- Windows installation/restart, external MCP host, CUDA/GPU, large-site, and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. This increment uses only light syntax checks and focused training/settings/worker regression tests; the broad test suite was not run.
