# Implementation log — v2.1.10.61.1.5

1. Completed strict same-origin validation on browser writes (scheme/host/effective port and Origin serialization shape).
2. Added explicit, validated Uvicorn trusted-proxy IP/CIDR configuration; disabled proxy-header handling in desktop mode.
3. Hardened COG source and destination path validation before native GDAL I/O; fixed the pre-resolution symlink-check bypass.
4. Strictly validate COG blocksize types; do not coerce/truncate floats or strings.
5. Fixed stale version markers in dataset output and optional installers.

New regression modules/cases only; no existing test assertions were changed.
