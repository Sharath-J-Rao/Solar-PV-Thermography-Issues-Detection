# Multidiscipline source audit — v2.1.10.61.1.8

## Review statement

AI-assisted multidisciplinary review only; no external human reviewers or 10-year-experience engineering team were engaged. Review lenses include backend/runtime, training/GPU resource behavior, raster/geospatial correctness, security, Windows deployment and QA. The implementation is checked with focused regression tests and static compilation/AST checks; this is not a human line-by-line certification.

## Finding — medium: CUDA device string parsing mismatch

The training device resolver preserves explicit torch-style `cuda:N` strings, while the DataLoader worker selector only recognized generic `cuda`, numeric IDs and a small multi-GPU form. Thus an explicit GPU device string could leave automatic worker selection on its manual default, commonly zero. In addition, booleans are instances of `int` in Python and could be mistaken for device indices.

**Resolution:** normalize strings case-insensitively, recognize `cuda:N`, explicitly reject bool from integer-device detection, and accept device objects whose `.type` is `cuda`. Existing worker-count caps are unchanged pending real measurement.

## Cumulative audit corrections

- Categorical palette GeoTIFF rendering and Rasterio enum detection corrected.
- FastAPI lifespan and bounded worker-reaper join.
- Worker lifecycle, PID identity, context/database paths and cleanup hardened.
- Hosted large-file upload staging/assembly resource headroom, chunk streaming, resumability and same-host cross-process locks.
- Strict Origin and reverse-proxy trust, COG symlink/reparse protection.
- Backup/restore request injection and inference/training API-worker boundaries improved.

## Verification limits

The combined focused selection passed 113 tests. Static and archive checks are specified in validation. Actual 4090 speed, AMP precision parity, Windows CUDA acceptance, real-site detection accuracy, official MCP host integration and distributed object storage remain open. Shared interpreter deployment preflight is affected by missing optional ONNX Runtime and an unrelated `moviepy`/Pillow dependency conflict; target clean-install verification remains necessary.
