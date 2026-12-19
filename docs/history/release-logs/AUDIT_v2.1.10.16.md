# Engineering audit — v2.1.10.16

## Implemented in this increment

### Ingestion boundaries

- Asset paths are expanded and resolved strictly to regular files before inspection.
- Unsupported extensions are rejected before source hashing.
- TIFF/GeoTIFF metadata validation now checks positive width, height and band count, and finite affine-transform coefficients.
- The 250-million-pixel cap applies to ordinary still images only; large GeoTIFFs remain available through windowed reads.
- Raster window offsets/dimensions reject booleans, floats, negatives and zero-sized windows.
- Band indexes are range-checked and duplicates are rejected. A scalar band request continues to return a 2D array, preserving the previous reader contract.
- Numeric non-finite samples are excluded from the validity mask.
- Palette access checks band bounds and full 0..255 palette coverage.
- Image window reads apply the same whole-image pixel cap and retain grayscale values/alpha validity.
- Annotation tile rendering now passes inspected asset kind into the reader. It avoids hashing a multi-gigabyte source file on every tile request.

### Filesystem boundaries / deployment

- `resolve_within_root()` is now the shared symlink-aware containment implementation for the Label Inspector, configured training run directories, run-metrics paths, prepared virtual datasets and generated-cache cleanup.
- The inference-only dependency profile was already present and is maintained: ONNX Runtime is separate from the training dependencies; the normal inference launcher does not install the full training stack.

## Static review observations

- Active project version is 2.1.10.16 in package metadata, core version module, live UI header, generated dataset comment and four Windows launcher/installer files.
- The protected model/optimizer declarations are unchanged: five YOLO26-OBB sizes and seven optimizer options remain selectable.
- The module-dimension UI/API workflow from `.14` remains present.
- The 41-class folder-supervision trainer remains in the source tree.

## Remaining engineering / production gates

1. No tests were run in this increment. Existing test files were not edited or added. Static parsing is not runtime verification.
2. Clean Windows install, Windows path edge cases and target-machine dependency installation remain unverified.
3. Real `.pt`/ONNX parity, CPU/CUDA provider selection, and inference-only runtime behavior need acceptance on target systems.
4. Actual DJI/FLIR/Sentera radiometric adapters and reference-temperature comparisons remain pending representative licensed sensor samples.
5. LightGlue/PyCOLMAP native install and real-flight control-point accuracy remain pending.
6. Representative prior-version database migration, disaster recovery, site-level accuracy and production-scale concurrency remain pending.
7. Shared path resolution narrows symlink traversal but does not claim race-free protection against an attacker able to replace symlinks between validation and file operations. Highly hostile multi-user service deployments need OS-level handle-based containment and a dedicated security review.
8. External production-platform connection remains deferred until its API/authentication contract is available.

## Release judgement

This is a source-level hardening increment with static validation only. It is not a claim of zero defects or production certification.
