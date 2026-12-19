# Solar PV Thermography Detection App v2.1.10.16

## Two implementation sequences

1. **Ingestion safety/performance:** validate type and metadata before hashing; validate windows, raster bands, transforms, palettes and finite samples; cap ordinary still images; remove repeated full-file hashing from annotation tile requests.
2. **Filesystem/deployment boundaries:** centralize symlink-aware path containment for Label Inspector, run folders, prepared datasets and generated-cache cleanup. Preserve the already-implemented inference-only dependency profile rather than duplicating it.

## Compatibility preserved

- 41 canonical classes.
- YOLO26-OBB N/S/M/L/X and all seven optimizer choices.
- Folder-level class-selective supervision for both OBB heads and the existing optimizer-step classifier protection.
- Make Dataset mapping with Coldspot excluded.
- Existing `.pt` and ONNX backends, Option 2 raw-image-primary workflow and localization chain.
- Existing module-dimension capture and export metadata.

## Validation limitations

No tests were run or changed. Static checks are detailed in `VALIDATION_v2.1.10.16.md`. Windows, native GPU, radiometry, field accuracy and production concurrency require target-environment verification.
