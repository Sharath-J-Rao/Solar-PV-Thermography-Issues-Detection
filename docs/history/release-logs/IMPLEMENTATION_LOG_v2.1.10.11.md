# Implementation log — v2.1.10.11

## Baseline
Advanced-localization v2.1.10.10 supplied by the user. Existing product structure and 41-class schema retained.

## File-by-file changes
| File | Change |
|---|---|
| `thermoai/supervision.py` | Added strict JSON manifest, class taxonomy, group mapping and mask validation; enforced size and decoding guards; resolve relative manifest paths from the prepared dataset YAML. |
| `thermoai/yolo26_obb.py` | Validate the prepared dataset/supervision contract before model construction and enforce reserved training arguments so UI overrides cannot replace data, trainer, model task or configured image size. |
| `thermoai/annotation.py` | Added safe bounded overview rendering for ordinary image sources while retaining raster-window overview rendering for GeoTIFF. |
| `thermoai/api.py` | Added Host-header allowlisting, same-origin checks for browser write requests, and baseline security response headers. |
| `tests/test_supervision_manifest.py` | Added positive and negative cases for manifest schema, 41-class declaration, class ordering, group references, mask indices, duplicate indices and relative manifest paths. |
| `tests/test_yolo26_obb.py` | Replaced the previously invalid training fixture with a complete automatic supervision manifest; asserted reserved training arguments are not overridden; added pre-model-build rejection test. |
| `tests/test_annotation_image_overview.py` | Added JPEG overview and local API Host/Origin/security-header regression tests. |
| `tests/test_settings_persistence.py` | Aligned launcher test expectations with the current validated PowerShell folder resolver instead of the obsolete inline `set /p` path behavior. |
| `.github/workflows/ci.yml` | Added Linux/Python 3.10 + 3.12 and Windows/Python 3.10 checks, plus a pinned YOLO26 runtime job. |
| `pyproject.toml` | Updated package version to 2.1.10.11. |
| `thermoai/__init__.py`, `thermoai/api.py`, `thermoai/ui.py`, `thermoai/dataset_builder.py`, `run_api.py`, launcher/install batch files | Synchronized active runtime and installer version markers. |
| `README.md`, `STATUS.md`, `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` | Updated active release documentation and audit status; preserved historical per-release notes. |
| `RELEASE_NOTES_v2.1.10.11.md`, `AUDIT_v2.1.10.11.md`, `VALIDATION_v2.1.10.11.md` | Added release, audit and validation records. |
| `.gitignore` | Removed duplicate repeated patterns while retaining runtime/data exclusions. |

## Runtime-safety rules retained
- Manifest validation runs without importing Torch or Ultralytics, so invalid inputs are rejected before a heavyweight model is loaded.
- Automatic folder-level supervision remains training/validation-only; inference remains fully automatic.
- No user-supplied class override can replace the validated dataset, trainer, model task or trained image dimensions.
- Loopback API continues to bind to `127.0.0.1`; hostile Host headers and cross-origin browser writes are rejected.

## Follow-up backlog
See `AUDIT_v2.1.10.11.md` and the master implementation register. The next increments should address backup/restore, ingestion edge-case hardening, Windows clean-machine support, runtime job recovery and production observability. Vendor radiometry and accuracy require reference datasets and cannot be validated using synthetic data alone.
