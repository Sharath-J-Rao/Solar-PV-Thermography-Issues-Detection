# Release notes — v2.1.10.61.1.10

Audit/progress release. Main implementation numbering remains reserved for v2.1.10.62+.

## Training input resource guardrails

- Added `thermoai.training_performance` with a conservative RAM-aware DataLoader prefetch-factor selector.
- The custom folder-supervision OBB trainer applies the selected factor before Ultralytics' lazy persistent iterator is constructed.
- Linux cgroup v2/v1 memory headroom is preferred, so container-limited deployments do not size the queue from host-wide memory.
- Native Windows `GlobalMemoryStatusEx` and POSIX available-page probes remove a hard dependency on `psutil`; `psutil` remains an optional fallback.
- Supported scalar, tuple and list image dimensions, malformed-bound validation and known-low-memory behavior are covered by regressions.
- Fixed the custom trainer's missing `LOGGER` import so the training DataLoader setup path can log its effective prefetch setting.

## Behavior preserved

The change adjusts only the number of prefetched batches. It does not change sample order, data augmentation, label interpretation, detector architecture, model math, optimizer settings or loss calculations. The memory model is a queue-depth guardrail, not a full RSS predictor.

## Validation limits

Focused regression selection: 137 passed. Python AST parsing and compileall passed. A PyTorch DataLoader smoke check confirmed that changing `prefetch_factor` before its first iterator is created updates the actual multiprocessing iterator. This audit runtime has CPU-only PyTorch and does not have the pinned Ultralytics training package or an RTX 4090; full custom-trainer integration and GPU throughput still require the target training environment.
