# Training performance diagnostics — RTX 4090 and other CUDA systems

## Changes made in v2.1.10.61

The v2.1.10.60 training loop copied the current loss tensor to CPU and synchronously flushed the live-metrics JSON file after every batch. On CUDA, reading the tensor on the host can wait for outstanding device work; doing this every iteration defeats some asynchronous execution and input/compute overlap. Live dashboard data is not durable state, so v2.1.10.61 throttles this read/write path to once every 1.5 seconds and once at epoch end, and keeps the replacement atomic without an `fsync` per batch.

CUDA training also used `Workers=0` by default. That makes image loading and the custom OBB augmentation pipeline run in the training process. `AutoWorkers` now defaults on for CUDA: it selects 2–8 workers based on logical CPU count and caps at 4 on Windows. CPU-only training is unchanged. Disable `AutoWorkers` to use the manually selected `Workers` value exactly.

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
