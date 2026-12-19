# Implementation log — v2.1.10.61.1.10

## Item 1 — RAM-aware training prefetch

**Finding:** Ultralytics 8.4.231's shuffled training loader defaults to a prefetch factor of four batches per worker. On large images and batch sizes this can multiply queued host-memory consumption. The initial implementation also relied on optional `psutil`, which is not declared by the project; clean installs could silently use a generic fallback rather than current RAM.

**Changes:**
- Added native host memory probes for Windows and POSIX.
- Prefer cgroup v2/v1 headroom on Linux containers.
- Keep psutil optional, not required.
- Estimate per-worker queue memory from batch size, image dimensions and two uint8 RGB buffers per sample.
- Cap estimated queue budget at the lower of 2 GiB and 10% of available RAM; use a conservative fallback only when the OS memory probe is unavailable.
- Apply the factor before the DataLoader's lazy iterator is created.
- Fixed missing `LOGGER` import in `FolderMaskOBBTrainer`.
- Added three regression cases for cgroup parsing, bounded low-memory behavior and malformed dimensions/factor inputs.

**No change:** The code does not force a new worker count or change training/data semantics. Prefetch factor has a one-batch-per-worker minimum imposed by PyTorch.
