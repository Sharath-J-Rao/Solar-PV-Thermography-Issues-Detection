# Implementation log — v2.1.10.67

## Scope

Dataset-preparation increment on the v2.1.10.65 baseline. This release closes the requested Poly/Thin-film source-folder stratification and grayscale dataset preparation work needed before model training.

## Implemented changes

1. Reworked source-folder holdout to apply the requested validation fraction independently to each module technology (`crystalline_silicon`/Poly and `thin_film`). Whole folders remain intact; at least one ordinary folder remains in training per technology; reviewer-created training-only sources cannot be selected for validation.
2. Class-coverage protection is now technology-local. A class observed in Thin-film cannot be counted as training coverage for a Poly source, or the reverse. The prepare result and dataset manifest report per-technology folder counts, selected counts, actual fractions, and any reductions caused by class coverage.
3. Added `thermoai.grayscale_dataset` for a distinct grayscale dataset mirror under `<selected Datasets root>/gray scale/<technology>/<dataset>_gray`.
4. Integrated mirror creation into both single-site Make Dataset and recursive/batch Make Dataset. A mirror failure is surfaced as a build failure rather than silently claiming a complete dataset.
5. Image stems, matching YOLO label stems, and georeferencing sidecars receive `_gray`; YAML `path:` and image-list entries are rewritten to the mirrored root/filenames; export-manifest image/label paths are updated.
6. Already-grayscale files (including grayscale palette images and RGB images with identical channels) are copied byte-for-byte. Non-grayscale colour and colour-palette images are converted to 8-bit luminance.
7. Mirror creation is staged and atomically promoted. A completion marker plus source signature allows complete unchanged mirrors to be skipped and incomplete/changed mirrors to be repaired. Source datasets are never modified.
8. Normal dataset discovery excludes the `gray scale` mirror directory to prevent accidental double-counting. Selecting the `gray scale` folder itself remains supported.
9. Train → Scan & prepare now reports grayscale, palette, and other image-mode counts. The standard Ultralytics/OpenCV path keeps the model at three input channels; grayscale and palette inputs are expanded by the standard color loader rather than changing pretrained model channel count.
10. Kept the base batch size at 8 and aligned built-in RGB/IR GPU presets to 8 as requested.
11. Make Dataset UI displays original and grayscale output paths and offers separate actions to train on either dataset tree.
12. Made thermal-safe HSV defaults explicit: hue/saturation augmentation disabled by default, mild value augmentation (0.2), and all four CPU/GPU presets apply the same values to avoid changing false-colour thermal palettes.
13. Added regression coverage for per-technology allocation, cross-technology class-coverage isolation, grayscale/palette compatibility, mirror naming/rewrite/skip/repair behavior and single/batch Make Dataset integration.

## Retained baseline

All other v2.1.10.65 application functionality and historical release records are retained. This increment does not claim completion of the four larger MCP Co-Pilot, AI-controlled training, API modularization or independent-worker workstreams.


## v2.1.10.67 patch — Make Dataset seam clipping correction

- Added `table_disorientation` to the class-aware tile-spanning set.
- Tracker Malfunction, String Hot (`string_failure`), String Short Circuit (`string_reverse_polarity`) and Table Disorientation are clipped to internal tile boundaries and represented by valid per-tile OBB labels. These classes no longer cause candidate tiles to be omitted solely because the geometry crosses an internal tile seam.
- Preserved the strict safety behavior for issue geometry truncated by the outer orthomosaic boundary and for partial fragments of other issue classes.
- Updated export manifest policy text and Make Dataset result UI to report seam-clipped issue labels separately from tiles blocked by unsafe partial issues.
- Preserved PNG-only crop output; no image-format changes were made.
- Added regression coverage for all four retained classes, the strict behavior for non-spanning classes and source-raster-edge truncation.
