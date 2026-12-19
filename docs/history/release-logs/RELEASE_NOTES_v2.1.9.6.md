# Solar PV Thermography Detection App v2.1.9.6

## Raw-image inference throughput

- Raw thermal images are processed one complete frame at a time logically; no tiling or slicing is applied to raw images.
- CPU image decode/normalization runs concurrently in a bounded worker pool.
- One loaded YOLO26-OBB model performs bounded GPU batches (default 8 images).
- The raw batch is split into smaller batches after CUDA out-of-memory errors; the reduced size is reused for subsequent batches in the same run.
- A failure on an individual image is isolated and does not cancel the remaining images.
- Results preserve source order and each image's own pixel-coordinate system.
- Only images with accepted detections are copied to the sibling folder `images detected with anomaly`.

## Settings

- `RawBatchSize`: 1–32, default 8.
- `RawLoadWorkers`: 1–16, default 4.
- The old `MaxWorkers` key remains unused for backward compatibility and is not repurposed.

## Orthomosaic compatibility

- Orthomosaic-only inference retains the overlapping tile workflow and cross-tile duplicate merging.
- Raw-image modes do not call the tile generator.

No tests were written, modified, or run. The four changed Python modules were syntax-compiled only. RTX 4090 performance, VRAM usage and end-to-end Windows behaviour have not been measured in this environment.
