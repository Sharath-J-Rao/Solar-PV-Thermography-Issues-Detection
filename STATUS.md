# SolarPV status — v2.1.10.61

The v2.1.10.61 increment prioritizes training throughput before further roadmap work:

- Removed per-batch CUDA-to-CPU loss synchronization from the live-metrics callback by throttling snapshots to 1.5 seconds and epoch end.
- Removed per-update `fsync` for transient live dashboard JSON while retaining atomic replacement.
- Enabled conservative CUDA DataLoader worker auto-tuning by default (2–8 workers, Windows cap 4), with an explicit manual override.
- Added GPU/runtime/training configuration fields to `run_metadata.json` so a target-machine benchmark can establish whether the RTX 4090 is input-bound or compute-bound.

See `TRAINING_PERFORMANCE_DIAGNOSTICS.md`, `RELEASE_NOTES_v2.1.10.61.md`, `IMPLEMENTATION_GAPS_v2.1.10.61.md`, and `VALIDATION_v2.1.10.61.md`. The RTX 4090 benchmark remains unverified because this build environment has CPU-only PyTorch and no Ultralytics installation.
