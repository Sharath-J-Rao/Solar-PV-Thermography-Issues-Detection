# v2.1.9.5 — Full-frame raw inference and anomaly image export

- Raw thermal images are no longer sent through the orthomosaic tile-window engine.
- Each raw image is read once at its original dimensions and passed to YOLO26-OBB once as a full frame; no tile slicing, overlap, padding, or cross-tile merging is applied to raw images.
- Orthomosaic GeoTIFF inference continues to use overlapping source windows (default 640×512) and restores OBBs to source raster pixel coordinates before overlap deduplication.
- Standalone raw batch and raw fallback now copy each image with one or more accepted detections into a sibling folder named `images detected with anomaly`, beside the selected raw-image folder.
- Source images are never moved or modified. Nested source-folder structure is preserved in the anomaly output folder to prevent filename collisions.
- The app tracks files it copied in `.solar_pv_anomaly_manifest.json`; on the next run it removes only previously app-generated copies listed by that manifest, not unrelated user files.
- Raw-image progress is reported as image N of M; per-image results are marked `full_image` and show `no tiling` rather than `0 tiles`.
- The Run Console reports the anomaly-output folder, number of copied images, and any copy failures.

No tests were written, changed, or run. Windows UI and RTX 4090 inference remain to be confirmed on the user's machine.
