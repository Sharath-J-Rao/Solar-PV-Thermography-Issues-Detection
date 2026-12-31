# CP0296 — Batch detection and feedback reset

CP0296 bounded detection IDs, faster feedback reset, UI duplicate-click guards, safer cache defaults. Targeted live regression run passed; live backend restart and actual batch rerun pending.

- Long detection identifiers are hashed deterministically; original source provenance is retained.
- Bulk clear validates all targets before deleting and updates negative registry once.
- Clear operations refuse active training/inference and report file errors; UI prevents duplicate clear clicks and stale responses.
- Cache cleanup preserves backup ZIPs, exports and package caches by default.
- QGIS unchanged; original data and checkpoints preserved.
