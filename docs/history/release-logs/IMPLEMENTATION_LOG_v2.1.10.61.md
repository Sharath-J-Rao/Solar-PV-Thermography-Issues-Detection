# Implementation log — v2.1.10.61

## Priority 1: address CUDA training throughput before expanding the roadmap

### Findings in the v2.1.10.60 source

1. The `on_train_batch_end` metrics callback read the loss tensor onto CPU on every batch. On CUDA, that read can synchronize outstanding GPU work and interrupt asynchronous execution / overlap.
2. The same callback atomically wrote `live_metrics.json` and called `fsync` on every batch. The metrics file is transient dashboard state, so a durable disk flush per iteration was unnecessary.
3. The default `Workers=0` forced Ultralytics to load and augment data in the training process unless an operator manually configured workers. This is a common cause of low GPU utilization on a fast GPU.

### Implemented in v2.1.10.61

- Live batch telemetry is now throttled to at most one update every 1.5 seconds, with a forced update at epoch end. Loss values are not copied from CUDA to CPU for every batch.
- Transient `live_metrics.json` updates remain atomically replaced but no longer call `fsync` on every write. Epoch results and checkpoint files retain their normal trainer persistence behavior.
- Added `AutoWorkers` (enabled by default). CUDA training selects a conservative worker count from logical CPU cores, bounded to 2–8 and capped at 4 on Windows. CPU-only training keeps the configured worker count. Turning off AutoWorkers restores the exact manual `Workers` value.
- Every run's `run_metadata.json` now records the effective device, PyTorch/CUDA versions, detected GPU name/memory/compute capability when available, AMP, effective worker count, cache setting, and deterministic mode.
- Added a dedicated 4090-oriented troubleshooting guide. It explains the evidence still required from the target machine and how to separate input-pipeline starvation from GPU compute limits.

### Validation limits

- The build environment has CPU-only PyTorch 2.10.0 and does not have Ultralytics installed. It cannot execute a real CUDA training benchmark or validate the user's RTX 4090.
- The test suites were not edited. Only focused training/settings/worker regression tests and syntax checks are run for this increment.
