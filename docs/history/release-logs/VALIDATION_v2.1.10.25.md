# Validation report — v2.1.10.25

## Completed checks

- Python `compileall` for all application modules and worker entry points.
- Embedded UI JavaScript syntax checked with Node.js.
- `pyproject.toml` parsed; package version verified as 2.1.10.25.
- Synthetic SQLite smoke check: v8 fresh migration, persisted class/OBB edits, review decision, exclusion, default exclusion filtering, and three-step undo.
- FastAPI integration smoke check: review decision → reviewed JPEG ZIP regeneration → exclude-all refusal (HTTP 409 rather than stale ZIP) → undo → successful refreshed ZIP.
- Settings persistence smoke check for the separate Testing data path; API route registration and metre/legacy-mm normalization checks.
- Synthetic TIFF-to-JPEG metadata round-trip check for EXIF main tags; TIFF storage offsets are treated as format-specific and retained in source inventory.
- Test files were not modified.

## Additional independent verification in this packaging pass

- `python -m pytest -q tests/test_backup_restore.py`: **4 passed**.
- Linux symlink smoke checks: backup rejects a linked managed settings file; restore rejects a linked managed settings target before mutation; database validation rejects a symlink.
- Support-bundle smoke checks: linked log files and linked log directories are excluded; generated bundle remains beneath application home.
- Version consistency check: `pyproject.toml`, `thermoai.__version__`, all four Windows launcher/installer `APP_VERSION` markers, and generated dataset YAML header agree on `2.1.10.25`.
- Python compilation and embedded JavaScript syntax checks passed in this packaging pass.

## Not executed / not claimed

- Full pytest suite; not run and no test files added/changed.
- Full browser/GUI responsive acceptance at 320–1920 px.
- Full inference run and reviewed ZIP regeneration with representative raw drone images.
- DJI/FLIR/Sentera real-camera EXIF/GPS/ICC/XMP round-trip on vendor source files.
- Windows clean-machine installation, process recovery, CUDA/DirectML, MuSGD, training, ONNX parity or field accuracy/performance.
- GitHub Actions scanner runs.

## Result

Source compilation, JavaScript syntax, TOML metadata, database review workflows and a synthetic TIFF-to-JPEG metadata case passed. Hardware-, browser-, vendor- and site-level acceptance remains open.
