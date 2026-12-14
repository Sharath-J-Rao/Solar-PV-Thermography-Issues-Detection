## V2.9.3 — Python 3.10 startup compatibility

Restored Python 3.10 startup and expanded optional component CI. Windows and GPU acceptance pending.

# Changelog

## 2.1.10.69.4

- Retains the existing Solar PV thermography inference and Detect & Review workflows.
- Includes the persisted inference project/run identity correction, Windows launcher and runtime regressions, raster display-profile cache invalidation, and bounded training worker selection documented in the release implementation record.
- Includes hosted chunked GeoTIFF upload sessions with resumable chunks, local-filesystem locking, storage admission checks and bounded concurrent streams.
- Keeps the 41-class thermal model contract and the existing YOLO26-OBB / ONNX inference paths.
- Does not claim production-ready RGB or multi-band reflectance inference, site-level precision/recall, clean Windows installation acceptance or target-hardware performance certification.

Subsequent production-audit corrections are recorded in later entries below as they are committed.
