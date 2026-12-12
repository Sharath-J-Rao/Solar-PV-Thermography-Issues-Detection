<div align="center">

# 🔥 Solar PV Thermography Issues Detection

**Find the faults hiding in drone thermal imagery of solar plants — then review, map and export them.**

[![CI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/workflows/ci.yml/badge.svg)](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/workflows/ci.yml)
[![Security](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/workflows/security.yml/badge.svg)](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/workflows/security.yml)
![Release](https://img.shields.io/badge/release-v2.1.10.52-orange)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12-blue)
![Model](https://img.shields.io/badge/model-YOLO26--OBB-7b2cbf)
![Classes](https://img.shields.io/badge/QC%20classes-41-success)
![Platform](https://img.shields.io/badge/platform-Windows%20first-lightgrey)

</div>

---

## ✨ What it does

A **local-first** desktop-style application (FastAPI backend + browser UI, bound to `127.0.0.1` only) that takes a drone IR survey from raw frames to a reviewed, georeferenced defect map.

| | |
|---|---|
| 🎯 **Detect** | 41-class QC taxonomy with **oriented bounding boxes** on YOLO26-OBB (N / S / M / L / X) |
| 🗺️ **Map** | Raw-image and orthomosaic inference with feature-verified registration to GeoTIFF |
| 🧑‍🔬 **Review** | Edit and reclassify OBBs, soft-exclude false positives with undo, full review history and run lineage |
| 🧩 **Associate** | Optional PV-module polygon layer (GeoJSON, plus Shapefile/GeoPackage via Fiona): detections are matched to module IDs, with ambiguous and unmatched cases kept explicit |
| 🏋️ **Train** | Class-selective folder supervision, explicit negative samples, hard-negative crops mined from reviewer-excluded detections, optional thermal contrast profiles shared with inference, seven optimizers |
| 📦 **Export** | GeoJSON, review CSV/JSON, and an images ZIP with original + OBB-annotated copies (EXIF/GPS/ICC/XMP preserved) |
| 📖 **Guide** | Advisory field-guidance panel (thermal patterns, recommended checks) tied to the module technology of the run; never changes class, confidence or labels |
| 📡 **Observe** | Live job progress over Server-Sent Events (polling fallback), per-phase timing, bounded paginated review API for very large runs |
| 🤖 **Co-pilot** | In-app AI Co-Pilot tab: text chat with provider status, plus a training-recommendation flow that proposes constrained settings and starts nothing until you confirm separately. Optional MCP server (`mcp` extra) with a setup helper for external assistants. The chat has no tools and cannot start, stop or modify jobs |
| ☁️ **Deploy** | Desktop by default; opt-in hosted mode (`SOLARPV_DEPLOY_MODE=hosted`) with token auth, data-root sandbox, chunked uploads, CPU/CUDA Docker images and compose file. See [HOSTED_DEPLOYMENT.md](HOSTED_DEPLOYMENT.md) |
| ⚡ **Accelerate** | ONNX inference with explicit Auto / CPU / CUDA / DirectML selection, CPU fallback and persisted provider reporting |
| 🛡️ **Operate** | SQLite store, rotating logs, support bundles, symlink-safe backup / restore, deployment preflight, disk-space guards, managed artifact retention |

## 🧭 How it fits together

```mermaid
flowchart LR
    A[Drone IR frames<br/>+ orthomosaic GeoTIFF] --> B[Ingest & validate]
    B --> C[Annotate / Make Dataset]
    C --> D[Train<br/>YOLO26-OBB]
    D --> E[(Model registry<br/>.pt / .onnx)]
    B --> F[Detect<br/>3 inference modes]
    E --> F
    F --> G[Review<br/>& reconcile]
    G --> H[Export<br/>GeoJSON · CSV · Images ZIP]
    G -. missed issues .-> C
```

### Three inference modes

1. **Raw thermal images** — each frame processed whole; anomalous frames copied to a sibling `images detected with anomaly` folder.
2. **Orthomosaic GeoTIFF** — overlapping tiles (near-empty tiles with <1% valid pixels are skipped by default and reported separately), OBBs restored to map space, cross-tile duplicates merged.
3. **Option 2: raw-image primary** — raw detections are authoritative once registered to the orthomosaic; orthomosaic detections fill gaps (`orthomosaic_gap_fill`).

> A persistent warm inference worker serves jobs serially, with duplicate-job protection. Optional pose-aware Geo-NMS uses explicit off-nadir metadata only, and a GSD mismatch against the model's training scale raises an advisory warning; neither alters pixels or map geometry.

> Any oriented box with a corner outside the source image is discarded whole — never clamped.

## 🚀 Quick start

### Windows

1. Install **Python 3.10**.
2. Run `Install_Training_Components.bat` (training + ONNX). Optional: `Install_Advanced_Localization_Components.bat`, `Install_Module_Vector_Components.bat` (Shapefile/GeoPackage module layers) `Install_ONNX_DirectML_Components.bat` (DirectML GPU inference) or `Install_ONNX_CUDA_Components.bat` (NVIDIA CUDA inference; TensorRT is intentionally not installed).
3. Launch with `Launch_Solar_PV_Thermography_Detection_App.bat`.

Training walk-through: [TRAINING_QUICKSTART.md](TRAINING_QUICKSTART.md). The launcher installs base dependencies itself, and the training installer picks one PyTorch build (CUDA if a supported NVIDIA driver is found, otherwise CPU) with PyTorch 2.9.1 and Ultralytics 8.4.231 pinned.

### Connecting an AI (optional)

Set `SOLARPV_AI_API_KEY`, `SOLARPV_AI_MODEL` and optionally `SOLARPV_AI_BASE_URL` (any OpenAI-compatible HTTPS endpoint, or `http://127.0.0.1` for a local model) before launching, then open the **AI Co-Pilot** tab. Only aggregate dataset metadata is sent for recommendations; typed chat is sent to the configured provider. For an external assistant (e.g. Claude Desktop) install `.[mcp]` and register `python -m thermoai.mcp_server` as a stdio MCP server; start, cancel and inference actions require your approval in the client.

### Developer install

```bash
python -m pip install -e ".[test,raster,image,inference]"   # add: training, localization
python -m pytest -q
```

| Extra | Adds |
|---|---|
| `inference` | ONNX Runtime |
| `raster` | rasterio, tifffile |
| `image` | Pillow, OpenCV (headless) |
| `training` | PyTorch, ONNX, pinned Ultralytics |
| `localization` | PyTorch, pycolmap |
| `vector` | Fiona (Shapefile / GeoPackage module layers; GeoJSON needs nothing extra) |
| `directml` | ONNX Runtime DirectML (use instead of `inference` on Windows) |
| `cuda` | ONNX Runtime GPU (mutually exclusive with the CPU and DirectML wheels) |
| `mcp` | Official MCP SDK (optional Co-Pilot server) |
| `test` | pytest, httpx, jsonschema |
| `quality` | ruff, mypy |

## 🗂️ Repository layout

```text
thermoai/      application package (API and routes, web UI, training, inference, store, geo, export, optional plugins)
config/        default settings and the 41-class taxonomy
schemas/       JSON schemas (annotations, review manifest, GeoJSON)
tests/         regression suite
reference/     supplied defect and remediation field guide (advisory source material)
docs/          release notes · validation · audits · implementation logs · handoff notes
Dockerfile · docker-compose.yml · HOSTED_DEPLOYMENT.md   container and hosted-mode deployment
.github/       CI, security scanning, Dependabot, issue / PR templates
deployment_preflight.py   environment / install check (also run by the launcher)
Check_Real_Directory.ps1  managed-folder reparse-point check (Windows)
onnx_provider_parity.py  CLI to compare ONNX provider outputs
STATUS.md      what is implemented and what is still open
```

## 🔐 Security & CI

- **CI** — Python 3.10 / 3.12 on Ubuntu, 3.10 on Windows, plus the pinned YOLO26-OBB runtime contract.
- **Security** — CodeQL (Python + Actions), Bandit, pip-audit across dependency profiles; Dependabot weekly.
- **Runtime** — loopback-only API, Host-header and cross-origin write protection, symlink-safe backup and support bundles.

See [SECURITY.md](SECURITY.md) to report a vulnerability.

## ⚠️ Validation notice

This project does **not** claim zero defects or production certification. Open gates: Windows/CUDA/DirectML runs, DJI/FLIR/Sentera radiometry, native localization, backup/restore acceptance on real databases, and flight-level accuracy. The last complete regression run (v2.1.10.47, Windows / Python 3.10.11) recorded 312 passed and 6 skipped. **v2.1.10.49 to v2.1.10.52 are UI and workflow changes that were not tested** (no pytest or browser checks). Hosted CodeQL, Bandit and pip-audit results are not yet confirmed. See [`docs/validation/VALIDATION_v2.1.10.52.md`](docs/validation/VALIDATION_v2.1.10.52.md) and [`STATUS.md`](STATUS.md).

## 🛣️ Roadmap

- AI Review Assistant and provider operations (final implementation stage)
- Durable job queue and multi-service hosted deployment
- PIX4Dmapper, PIX4Dmatic and Metashape calibration support
- Independent test-set evaluation and metrics
- Full extraction of the inference pipeline from API-owned construction
- Thin-film hotspot-like inference remapping (on hold)
- Optional TensorRT support (deferred)
- Windows, CUDA and DirectML hardware acceptance
- Compulsory module-dimension entry in the final version
- Trained multi-channel (RGB + reflectance) model support
- Vendor radiometric adapters and reference-temperature validation
- External platform connector

## 📚 Documentation

Start at the [docs index](docs/README.md). Latest: [release notes v2.1.10.52](docs/release-notes/RELEASE_NOTES_v2.1.10.52.md).

## 🤝 Contributing

Issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

<div align="center"><sub>Built by <a href="https://github.com/Sharath-J-Rao">Sharath J Rao</a> · v2.1.10.52</sub></div>
