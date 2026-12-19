# v2.1.9.4 — Inference Workflow Repair

- Rebuilt Detect & Review inputs so each mode has the required file/folder selectors.
- Added distinct backend handling for orthomosaic-only, orthomosaic-plus-raw-fallback, and standalone raw-image batch modes.
- Added recursive raw-image folder discovery for TIFF, BTF, JPG/JPEG, PNG, BMP, and WEBP.
- Added asynchronous inference jobs and live tile/image progress messages.
- Corrected the previous API path that ignored the selected mode and always called `run_asset`.
- Corrected the previous raw-fallback path so zero orthomosaic detections triggers raw-frame fallback.
- Replaced top-left crop preview with a full-extent scaled preview and source-coordinate restoration for review exports.
- Reused one raster/Pillow reader per asset rather than re-inspecting, re-hashing, and reopening per tile.
- Made class lookup use canonical taxonomy without loading checkpoint weights.
- Added/connected YOLO inference device and max-detections settings.
- Kept raw-frame detections in their own pixel coordinate spaces; no fabricated georeferencing is applied.

No tests were written, modified, or run. Static syntax compilation only; Windows UI/model/GPU inference not end-to-end verified.

- Inference now requires a trained .pt checkpoint; it will not silently run a randomly initialized model.
- Full-image preview metadata inspection no longer hashes the entire orthomosaic.
- The already-inspected orthomosaic metadata is reused by the inference pipeline rather than hashed again.

- Added a single bounded overview sample for consistent high-bit-depth raster stretching across tiles; this avoids independent per-tile contrast normalization.
- Raw batch review navigation keeps per-image edits while switching between images and starts on the first decodable item.
- Detection requires a trained checkpoint and clearly rejects untrained default architecture inference.

- Removed full-file SHA-256 calculation from the inference hot path; large orthomosaics are inspected for metadata without a full-file hashing pass.
- Moved orthomosaic validation before checkpoint loading in orthomosaic-only mode, so invalid input is rejected before model initialization.
- In combined fallback mode, an unreadable or unreferenced orthomosaic is recorded as an image-pixel error asset and the selected raw-image folder is still processed.
- YOLO prediction now reads the trained checkpoint's saved `imgsz` when available; source tile extraction remains at the selected native tile profile (for example 640×512).
- In combined mode, invalid/unreadable or unreferenced orthomosaics no longer prevent raw-folder fallback from running; readable dimensions remain available for preview without inventing georeferencing.
- The results viewer initially opens the first image with detections, so successful raw fallback results are not hidden behind a zero-detection orthomosaic.
- CSV/JSON review exports now include detections from every processed image in the batch, with each asset's own source-pixel coordinates.
- The inference status now reports the actual configured device, source tile dimensions, and checkpoint model-input dimensions after the model loads.
