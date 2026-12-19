# Release notes — v2.1.10.61.1.8

**Release type:** audit/progress checkpoint. Main implementation releases remain v2.1.10.62+.

## New — CUDA device parsing for training worker auto-selection

- `resolve_training_workers()` now recognizes explicit `cuda:N` device strings, including case-insensitive forms such as `CUDA:1`, when choosing DataLoader worker counts.
- Python booleans are excluded from integer GPU-device detection (`bool` subclasses `int` in Python); `True` and `False` no longer trigger CUDA auto-worker selection.
- Torch-style device objects with `.type == "cuda"` are accepted by the selector.
- Existing CPU-quota-aware worker heuristic and platform caps are unchanged; no unmeasured 4090-specific worker count is hard-coded.

## Carried forward

Includes the .61.1.7 worker-reaper bounded shutdown join, palette raster display correctness, FastAPI lifespan, and cumulative .61.1.x hosted upload, COG, proxy/origin and worker lifecycle hardening.

## Validation

- Combined training worker, lifecycle, upload/security, raster/palette and API regression selection: **113 passed, 2 warnings**.
- Warnings are Rasterio `NotGeoreferencedWarning` messages from synthetic fixtures.
- Static/packaging checks are recorded in `VALIDATION_v2.1.10.61.1.8.md`.
- RTX 4090 throughput measurement remains unverified on target hardware.
