# Implementation log — v2.1.10.16

This increment addresses two sequences: (1) ingestion boundary/performance hardening and (2) symlink-aware filesystem boundaries plus retention of the existing inference-only deployment profile.

## Sequence 1 — ingestion hardening and tile-read efficiency

| File | Change |
|---|---|
| `thermoai/ingest.py` | Added canonical existing-file resolution; validates supported extension before hashing; validates positive pixel-limit configuration; verifies raster width/height/band count and finite affine transform; applies image-pixel cap only to ordinary still images; validates integer window coordinates, raster band indexes and palette bounds; marks NaN/Inf numeric raster samples invalid; normalizes filesystem/hash/read failures as `IngestError`; preserves scalar-index 2D raster-reader semantics. |
| `thermoai/annotation.py` | `render_tile_png()` accepts an already-inspected asset kind; both dataset-export and interactive tile routes pass `info.kind` to the window reader, avoiding a metadata inspect and whole-file SHA-256 operation for every tile. |

**Performance effect:** before this change, the annotation tile reader called `inspect_asset()` with the default `calculate_hash=True` on each tile request. With the new handoff it does not hash the full source on each tile; the initial asset inspection remains the single provenance/hash point.

## Sequence 2 — filesystem boundary hardening and inference-only deployment review

| File | Change |
|---|---|
| `thermoai/filesystem.py` | Added `PathBoundaryError` and `resolve_within_root()`, a shared resolver that checks containment after symlink resolution and supports safe non-existing child paths. |
| `thermoai/labelinspector.py` | Replaced duplicate path containment implementations with the shared resolver while preserving `LabelError` at the router boundary. |
| `thermoai/api.py` | Applied the shared resolver to configured training run folders, run-metrics child paths, prepared virtual-dataset YAML/folder paths and generated-cache cleanup. This rejects path escapes through existing symlinks before reading or deleting files. |
| `pyproject.toml` | Version updated to 2.1.10.16. The existing optional dependency split is preserved: ONNX Runtime in `[inference]`; Torch, ONNX export and pinned Ultralytics in `[training]`. |
| `thermoai/__init__.py`, `thermoai/ui.py`, `thermoai/dataset_builder.py` | Updated active application version banners/metadata to 2.1.10.16. |
| Four `.bat` launchers/installers | Updated displayed and environment version metadata to 2.1.10.16. |
| `README.md`, `STATUS.md`, `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` | Added `.16` implementation status and clarified which runtime/deployment parts are already present versus still awaiting target-machine acceptance. |
| `AUDIT_v2.1.10.16.md`, `VALIDATION_v2.1.10.16.md`, `RELEASE_NOTES_v2.1.10.16.md` | Added this increment's audit, static validation boundary and release notes. |

**Inference-only finding:** the separate inference dependency profile was already implemented in `.15`; it was inspected and retained, not rebuilt. The normal launcher uses raster/image/inference extras. The training installer separately installs `[training]`. Module imports keep Torch/Ultralytics out of the regular inference-only startup path.

## Protected behaviour retained

- 41-class taxonomy; severity remains excluded.
- YOLO26-OBB N/S/M/L/X choices and all seven optimizer choices.
- Automatic folder-level supervision, both OBB heads, compatible augmentation groups and optimizer-step classifier-row/state protection.
- Make Dataset ten-class Hotspot remap; Coldspot excluded.
- `.pt` and ONNX backends, raw-image-primary Option 2 and orthomosaic gap-fill.
- Existing localization fallback, annotation exporter, review workflow and module-dimension metadata.
- No test files were modified, added or removed. No tests were executed.
