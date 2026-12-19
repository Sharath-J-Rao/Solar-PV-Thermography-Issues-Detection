# SolarPV v2.1.10.67 — balanced source holdout and grayscale dataset preparation

## Included

### Poly / Thin-film source-folder holdout

- Applies the requested validation fraction separately to Poly/crystalline-silicon and Thin-film source folders.
- Selects complete source folders only; image tiles from one source folder cannot cross into both train and validation.
- Keeps at least one ordinary source folder in training within each technology where a holdout is possible.
- Reviewer-created training-only data remains training-only.
- Class coverage is checked within each technology, so Thin-film sources cannot satisfy Poly training coverage and vice versa.
- The training preparation summary and manifest report each technology's available, requested and selected folder counts and achieved percentage. Whole-folder rounding and class-coverage restrictions are reported rather than hidden.

### Grayscale mirror during Make Dataset

- Both single-site and batch Make Dataset now create a grayscale mirror at `gray scale/<technology>/<dataset>_gray` below the selected dataset output root.
- The original dataset is preserved. The grayscale mirror is a separate selectable training source.
- Image filename stems and matching YOLO label stems receive `_gray`; world files, projection sidecars and PAM auxiliary files follow the renamed image.
- `data.yaml` / `dataset.yaml` roots, train/val image lists and export-manifest image/label paths are updated for the mirror.
- Already-grayscale images are copied byte-for-byte. Colour images and non-gray palettes are converted to 8-bit luminance.
- Creation is staged and promoted atomically. Complete unchanged copies are skipped; incomplete or changed mirrors are rebuilt.
- A normal scan of the parent Datasets folder excludes `gray scale`, avoiding accidental inclusion of both original and mirror. Selecting `gray scale` directly is supported.

### Grayscale/palette training and parameters

- Train → Scan & prepare records source image modes, including grayscale and palette-indexed files.
- The pinned YOLO/Ultralytics image pipeline continues to use its normal three-channel model input; OpenCV expands grayscale and paletted images to three-channel BGR. No one-channel model conversion is performed.
- Base batch size and built-in CPU/GPU presets default to **8**.
- Hue/saturation augmentation default to 0; value augmentation defaults to 0.2. All built-in presets explicitly retain these thermal-safe settings to avoid inventing hue/saturation changes in false-colour palette imagery.

## Validation

- Dataset/grayscale/holdout/batch Make Dataset focused group: **27 passed** (re-run during packaging).
- Additional training, worker, palette-raster, API, control and advisor regression selection: **89 passed** (re-run during packaging).
- Python `compileall`: passed.
- Embedded application JavaScript syntax check (`node --check`): passed.
- Full suite attempt reached the execution time limit before completing; no full-suite green result is claimed.
- ZIP CRC check is recorded in `VALIDATION_v2.1.10.67.md` after packaging.

## Limitations

This is the dataset-preparation release, not completion of the four larger workstreams. MCP Co-Pilot identity/external-host acceptance, advanced AI experiment management, full API modularization, independent worker lifecycle acceptance, RTX 4090 benchmarking, Windows/CUDA acceptance and production solar-site validation remain separate tasks.


## Patch correction: class-aware seam clipping

The Make Dataset builder now includes **Table Disorientation** alongside Tracker Malfunction, String Hot and String Short Circuit in the tile-spanning class policy. When one of these issue polygons crosses an internal tile boundary, the visible polygon portion is clipped to the tile and written as a labelled OBB instead of omitting the entire tile. The UI now distinguishes seam-clipped labels from tiles omitted for genuinely unsafe partial issues. PNG-only tile output is unchanged.

The crop guard remains strict when the source orthomosaic itself truncates an issue at its outer edge, or when another class with no approved partial-label policy crosses the tile boundary. Such fragments are not silently converted into background.
