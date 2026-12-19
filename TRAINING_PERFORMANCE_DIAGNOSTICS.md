# Training performance diagnostics — RTX 4090 and other CUDA systems

## Changes made in v2.1.10.61

The v2.1.10.60 training loop copied the current loss tensor to CPU and synchronously flushed the live-metrics JSON file after every batch. On CUDA, reading the tensor on the host can wait for outstanding device work; doing this every iteration defeats some asynchronous execution and input/compute overlap. Live dashboard data is not durable state, so v2.1.10.61 throttles this read/write path to once every 1.5 seconds and once at epoch end, and keeps the replacement atomic without an `fsync` per batch.

CUDA training also used `Workers=0` by default. That makes image loading and the custom OBB augmentation pipeline run in the training process. `AutoWorkers` defaults on for CUDA: it selects roughly half the CPUs visible to the process (bounded to 1–8, with a cap of 4 on Windows). It prefers process CPU quotas and CPU affinity over the host-wide logical CPU count, preventing containers or constrained workers from over-spawning. CPU-only training is unchanged. Disable `AutoWorkers` to use the manually selected `Workers` value exactly.

## v2.1.10.72 training-worker architecture and startup measurement

The training child no longer creates a headless API application merely to obtain its training handler. `run_training_worker.py` now composes SQLite, settings, the small worker host and `TrainingJobRunner` directly; the API keeps request preflight and dispatch only. The child does not import `thermoai.api`, FastAPI or Starlette. Its context now rejects database paths outside the application directory and linked/reparse-point paths before SQLite opens the database.

A local process-isolated startup comparison (three runs per path, with database/context setup performed before timing) measured median composition time of **7.56 ms** for the direct runtime versus **42.08 ms** for the prior headless `create_app()` composition. The direct path loaded **40 fewer modules** and showed approximately **2.3 MiB lower peak RSS** in this container. This measures Python worker composition only; it does not measure the GPU loop, DataLoader throughput, Windows process creation or RTX 4090 performance.

## What to verify on the target 4090

1. Start a short training run with AMP enabled and AutoWorkers enabled. Do not change model variant, tile size, batch, augmentation, or dataset between comparisons.
2. Inspect `runs/obb/<run-name>/run_metadata.json`. Confirm `training_device` is `0`, `cuda_available` is true, `gpu_name` identifies the expected RTX 4090, `amp_enabled` is true, and `workers_effective` is greater than zero.
3. Observe GPU utilization and dedicated GPU memory in Task Manager or `nvidia-smi` while the first warm-up batches are complete. Sustained low GPU utilization with low VRAM use suggests input-pipeline starvation; high, sustained utilization suggests the GPU is compute-bound instead.
4. Compare epoch duration and images/second over at least two steady-state epochs, excluding initial model warm-up, first-time cache build, validation, and checkpoint save time.
5. If GPU utilization remains low, compare `Cache=ram` only when the dataset comfortably fits in available system memory, and compare worker counts 2 versus 4. Avoid setting workers to the full logical-core count on a memory-constrained machine.
6. If GPU utilization is consistently high and memory is near capacity, reduce batch size or model scale only as needed; this is a GPU compute/memory limit rather than an input-pipeline problem.

## Evidence to attach for a definitive diagnosis

- `run_metadata.json` from the new run.
- The matching `training.log` and `results.csv`.
- GPU name/driver/CUDA/PyTorch version and a short utilization/VRAM observation.
- Dataset image count, image dimensions, storage medium, cache setting, model variant, batch size, and AMP state.

The release changes remove known host-side overhead but do not prove the RTX 4090 itself is operating correctly. Driver state, power limit, PCIe mode, thermals, VRAM pressure, dataset storage speed, and actual CUDA kernel behavior must be checked on that machine.


## Deterministic algorithms can constrain CUDA throughput

The Training Parameters schema previously defaulted `Deterministic=True`. The pinned Ultralytics 8.4.231 trainer passes this flag into its seed initializer at trainer construction, and the corresponding Ultralytics utility enables PyTorch deterministic algorithms and cuDNN deterministic behavior. PyTorch documents that deterministic operations tend to be slower and that disabling cuDNN benchmarking can reduce performance. This can materially limit CUDA throughput even when AMP is enabled; AMP does not override deterministic-kernel selection. See the pinned trainer source and PyTorch's [deterministic algorithms documentation](https://docs.pytorch.org/docs/stable/generated/torch.use_deterministic_algorithms.html) and [reproducibility notes](https://docs.pytorch.org/docs/stable/notes/randomness.html).

From v2.1.10.61.1.9, new settings files default `Deterministic=False`. Existing saved values are deliberately preserved. Check Training Parameters and turn the flag off manually when repeatability is not required. Training metadata now records the effective deterministic value, where it came from, and a CUDA performance note; the training log repeats the warning when deterministic CUDA execution remains active.

### Resume behavior

Ultralytics 8.4.231 restores training arguments from the checkpoint on resume and only permits a defined subset of settings to change. `deterministic` is not in that allowlist. The runner now reads the run's local `args.yaml` (without following a symlink) so metadata and warnings report the checkpoint's actual deterministic setting rather than the current UI preference. If that checkpoint records `deterministic: true`, a new run from checkpoint weights is required to switch to non-deterministic execution; ordinary resume preserves the checkpoint mode.

### What this change does not prove

This is a source-grounded throughput correction, not a measured 4090 speedup. No CUDA device is available in this audit environment. After installing this build on the target RTX 4090, compare two otherwise identical short runs with AMP on and AutoWorkers on, changing only Deterministic. Record warm steady-state images/sec, epoch duration, GPU utilization, VRAM and validation metrics. Keep the non-deterministic setting only if precision/recall remain acceptable for the solar-defect validation set.


## RAM-aware DataLoader prefetch guardrail — v2.1.10.61.1.10

The custom folder-supervision OBB training loader now reduces the Ultralytics training prefetch factor when the estimated in-flight image payload would exceed a conservative host-memory budget. The estimate uses batch size, configured image dimensions, worker count and two uint8 RGB-sized buffers per sample (payload plus an augmentation working-buffer allowance). It caps the queue budget at 2 GiB or 10% of currently available RAM, whichever is lower, with a bounded fallback when memory cannot be measured. The factor never drops below PyTorch's required one-batch-per-worker minimum.

RAM detection does not require `psutil`: Linux cgroup v2/v1 headroom is preferred to avoid using host-wide RAM when the app is container-limited; otherwise native POSIX available-page or Windows `GlobalMemoryStatusEx` probes are used. `psutil` is only an optional fallback for unusual platforms. The loader prefetch factor is updated before Ultralytics' persistent iterator is created. This changes queue depth only; it does not change sample ordering, augmentation, labels, model math or optimizer settings.

The memory estimate is a conservative queue-size guardrail, not a full RSS predictor. It does not replace measurement of dataset cache use, transform temporary allocations, pinned-memory behavior or target-machine throughput. Compare epoch duration, images/sec, host RAM and GPU utilization on representative training data before selecting final worker/prefetch settings for an RTX 4090 system.


## Related raster-accuracy guardrail — v2.1.10.61.1.11

Palette-indexed GeoTIFF display no longer clips negative, out-of-range, fractional or non-finite indices to the first/last colour in the lookup table. Such samples are rendered as invalid and excluded from the returned validity mask used by inference. Incomplete embedded 256-entry colour tables now fail explicitly rather than silently falling back to grayscale. This affects rendering/valid-pixel accounting only; it does not infer Celsius values or claim radiometric calibration.


## Rectangular image-size support — v2.1.10.61.1.13

The custom OBB trainer now passes Ultralytics' configured `imgsz` through without coercing it to a scalar. The prefetch helper accepts both a scalar square size and a two-element rectangular size, and applies its factor before the DataLoader iterator is created. This avoids a TypeError for training configurations that use a rectangular `[height, width]` image size.


## GeoTIFF band scale/offset display handling — v2.1.10.61.1.14

The inference/display reader now applies each selected GeoTIFF band's `scale` and `offset` metadata before computing the asset-wide percentile stretch and before converting windows into detector RGB input. This matters for multiband assets whose bands use different scale/offset values. Default `(scale=1, offset=0)` bands take the no-copy path. Palette-index rasters remain a separate indexed-colour path. This is a display/input-value transform only: integer-source calibration remains `raw_dn` unless a validated sensor-specific adapter establishes physical units, and no Celsius conversion is inferred from scale/offset tags alone.


## Non-finite scaled raster samples — v2.1.10.61.1.15

After per-band scale/offset is applied, the streamed raster reader now intersects the source nodata mask with `isfinite(transformed_values)`. Extreme but finite scale/offset metadata that overflows float32 therefore cannot count as valid pixels for nodata-skip thresholds or inference. This only changes invalid-sample accounting; it does not reinterpret source DN as temperature.
