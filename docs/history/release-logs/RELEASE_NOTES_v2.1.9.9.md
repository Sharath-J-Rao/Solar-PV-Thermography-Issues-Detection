# v2.1.9.9 — YOLO26-M-OBB folder-level supervision

## Training architecture

- Training is fixed to **YOLO26-M-OBB** with the complete 41-class taxonomy and `ultralytics==8.4.231`.
- The custom OBB criterion applies class-selective BCE to both the one-to-many and one-to-one E2E heads.
- The known-class set is derived automatically from the union of the YOLO classes labelled anywhere in each source dataset folder. All images and tiles in that folder share one mask.
- Classes outside that folder's union remain unknown and are excluded from classification loss and validation metrics. They are not treated as negatives.
- The optional source-folder `known_absent_classes` YAML field adds only classes whose absence has been explicitly verified throughout that folder. Example:

  ```yaml
  known_absent_classes:
    - diode_failure
    - module_reverse_polarity
  ```

- Registered Train → Negative Samples activate all 41 classes as negatives. Ordinary missing or empty source labels remain excluded.
- Mosaic, MixUp, CutMix and MixUp-mode Copy-Paste only combine source images with matching folder masks. Incompatible groups skip that mixed augmentation.
- AdamW is fixed for this custom path. Inactive classifier rows and corresponding same-shaped optimizer state are restored when a class is inactive throughout the full optimizer step, including accumulated microbatches and distributed class-union. EMA classifier rows are protected as well.

## Make Dataset

- Added an off-by-default option to map these source categories to the existing Hotspot class: Suspected Soiling, Dirt, Vegetation, Single Cell Hotspot, Multicell Hotspot, Shadow, Suspected Hotspot, Cracked Modules, Shade Induced Hotspot, and Junction Box Hot.
- **Coldspot is deliberately excluded.** The 41-class taxonomy is unchanged. The export manifest retains each feature's original source class and records the training class used.
- The tile pixels, feature geometries and source georeferencing are not altered by this label-only remapping.
- Native GSD is recorded in metres per pixel where CRS units support the calculation. Source imagery is not resampled or normalized to a common GSD.
- The default tile profile remains 640×512. Colour imagery remains colour; single-band imagery is represented as three identical channels for the three-channel model input.

## Inference and user interaction

- Production inference remains automatic. It does not request per-image class masks, manual class selection or training-supervision metadata.
- No new class, artificial grey image, dummy label or manual per-image unknown annotation is introduced.

## Verification boundary

- Existing automated tests were not run, written or modified.
- Python syntax, embedded UI JavaScript syntax, package version consistency, unchanged test files and ZIP integrity are checked before delivery.
- A Windows GUI session, CUDA/RTX training session, two-epoch tensor/gradient sanity run, optimizer-row runtime proof, 150-epoch run and production accuracy benchmark were not performed in this environment. A short training sanity run on the target Windows/GPU environment remains necessary before a long production training job.
