# Training worker resource benchmark — v2.1.10.72

## Method

Measured the worker service-composition segment in fresh Python processes, three repetitions per implementation. Both paths initialized the same SQLite schema and persisted job/context before the timer started. Only the runtime-composition segment was timed. The legacy comparison called `create_app(..., recover_jobs=False, worker_mode=True)` and attached the training context; the new path called `create_training_runtime(context)`.

## Results in this container

| Measurement | Direct training runtime | Previous headless API composition |
|---|---:|---:|
| Median composition time | 7.56 ms | 42.08 ms |
| Imported Python modules | 1,029 | 1,069 |
| Peak RSS (process high-water mark) | 98,876 KiB | 101,180 KiB |

The direct composition segment was approximately 82% faster in this local comparison, loaded 40 fewer modules and had approximately 2.3 MiB lower process high-water RSS. These measurements are environment-specific and are not a benchmark of epoch time or model throughput.

## Remaining target validation

The actual training workload still needs an RTX 4090 run with a fixed dataset, model, image dimensions, batch size, augmentation and AMP state. Record steady-state images/second, step time, data-loader wait, GPU utilization, VRAM, host RAM, CPU utilization, validation loss and class-wise precision/recall. Compare AMP on/off and manual worker counts only after the fixed AutoWorkers baseline is measured. Do not accept a speed increase if validation metrics regress beyond the agreed tolerance.
