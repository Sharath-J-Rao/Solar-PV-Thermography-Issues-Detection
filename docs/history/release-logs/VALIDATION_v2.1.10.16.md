# Validation report — v2.1.10.16

## Checks performed (static only)

- Parsed **35 application Python files** with `ast.parse`; no syntax errors were found.
- Parsed **5 non-test JSON files** successfully.
- Parsed `pyproject.toml` with `tomllib`; project version is `2.1.10.16`.
- Confirmed the `[inference]` extra contains ONNX Runtime and does not include Torch or Ultralytics.
- Confirmed the `[training]` extra retains Torch, ONNX export and `ultralytics==8.4.231`.
- Confirmed the active core package version is 2.1.10.16.
- Confirmed annotation tile rendering passes the cached inspection kind to `read_asset_window`.
- Confirmed five YOLO26-OBB variants, seven optimizer choices, `FolderMaskedOBBLoss`, module-dimension API and filesystem containment call sites remain in source.

## Test handling

No test command was run. No test file was opened for modification, edited, added or removed. This follows the explicit instruction not to run or touch tests unless authorized.

## Not verified

- Python import/runtime execution with all optional dependencies installed.
- Rasterio/Pillow native runtime on the target Windows environment.
- Real file ingestion benchmark on multi-gigabyte GeoTIFFs.
- Windows symlink/ACL/locked-file behaviour.
- `.pt` versus ONNX numeric parity, CPU/CUDA fallback, or production GPU inference.
- Proprietary sensor radiometric accuracy and real-flight geolocation.

## Interpretation

The checks establish source syntax, static dependency separation, version consistency and source-level handoff wiring only. They do not certify application runtime correctness or production accuracy.

## Release archive

- Archive is a sorted ZIP of the complete application source tree, including the existing `tests/` directory unchanged.
- Runtime caches, bytecode and local Git/virtual-environment folders are excluded.
- ZIP CRC integrity was checked after creation. Exact archive entry count, byte size and SHA-256 are provided in the delivery message/checksum file.
