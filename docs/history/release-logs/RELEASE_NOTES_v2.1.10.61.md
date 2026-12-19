# SolarPV v2.1.10.61 — CUDA Training Throughput Corrections

## Included

- Throttled live training metrics to avoid synchronizing CUDA loss tensors to CPU on every batch.
- Removed per-write `fsync` from transient dashboard telemetry while preserving atomic JSON replacement.
- Added CUDA-aware DataLoader worker auto-tuning, with a conservative Windows cap and a manual override.
- Added device, GPU, AMP, worker, cache, and deterministic-mode information to each run's metadata.
- Added `TRAINING_PERFORMANCE_DIAGNOSTICS.md` for target-machine verification on the RTX 4090.

## Important validation boundary

This release addresses two identified host-side sources of training stalls and the single-process default data loader. It has **not** been benchmarked on the target RTX 4090: the build environment has CPU-only PyTorch and no Ultralytics installation. The target machine must run a short controlled comparison and capture the generated `run_metadata.json` and training log before the issue can be called fully resolved.
