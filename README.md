# Solar PV Thermography Issues Detection

[![CI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/workflows/ci.yml/badge.svg)](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/workflows/ci.yml)

Local-first application for detecting and reviewing defects in drone thermal (IR) imagery of solar PV plants. It covers ingestion, annotation, YOLO26-OBB training, inference on raw thermal images and orthomosaics, human review, and georeferenced export.

**Current release: v2.1.10.16** (Python >= 3.10, Windows-first launchers, loopback-only API)

## Features

- 41-class QC defect taxonomy with oriented bounding boxes (YOLO26-OBB, N/S/M/L/X, seven optimizer options)
- Folder-level class-selective supervision and explicit negative-sample pool
- Three inference modes: raw thermal images (whole-image), orthomosaic GeoTIFF (overlapping tiles), and raw-image-primary with orthomosaic gap-fill
- `.pt` and validated ONNX inference/export backends (CUDA with CPU fallback)
- SQLite-backed projects, runs, detections, review events and lineage (schema v6)
- Georeferenced GeoJSON export, images ZIP with metadata-preserving OBB-annotated copies, module-dimension metadata, support bundles, backup/restore

## Quick start (Windows)

1. Install Python 3.10.
2. Run `Install_Training_Components.bat` (training/ONNX) and optionally `Install_Advanced_Localization_Components.bat`.
3. Start with `Launch_Solar_PV_Thermography_Detection_App.bat`.

### Developer install

```bash
python -m pip install -e ".[test,raster,image,inference]"   # add ,training or ,localization as needed
python -m pytest -q
```

## Repository layout

| Path | Contents |
|---|---|
| `thermoai/` | Application package (API, UI, training, inference, store, geo) |
| `config/`, `schemas/` | Default settings, class taxonomy, JSON schemas |
| `tests/` | Regression suite |
| `docs/` | Release notes, validation reports, audits, implementation logs |
| `STATUS.md` | Current implementation status and open gates |

## Validation notice

This release does not claim zero defects or production certification. Windows/CUDA training, vendor radiometry (DJI/FLIR/Sentera), native localization, backup/restore acceptance and field accuracy remain open gates. No tests were run for v2.1.10.19; see `docs/validation/VALIDATION_v2.1.10.19.md` and `STATUS.md`.

## History

Latest notes: `docs/release-notes/RELEASE_NOTES_v2.1.10.19.md`. Earlier releases are in `docs/release-notes/`.
