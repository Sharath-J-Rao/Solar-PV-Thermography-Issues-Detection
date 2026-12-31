<div align="center">



# HelioRise — Solar PV Thermography Workstation



![Release](https://img.shields.io/badge/release-v2.13.0.41-orange?style=for-the-badge)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)

[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)

![Detector](https://img.shields.io/badge/Detector-YOLO26--OBB-FF5722?style=for-the-badge)

![Classes](https://img.shields.io/badge/Taxonomy-41%20defect%20classes-8E24AA?style=for-the-badge)

[![Docker](https://img.shields.io/badge/Deploy-Docker%20Multi--Service-2496ED?style=for-the-badge&logo=docker&logoColor=white)](docker-compose.multi.yml)

[![MCP](https://img.shields.io/badge/AI-MCP%20%26%20Linked%20VLM-7C3AED?style=for-the-badge)](docs/MCP_COPILOT.md)

![Platform](https://img.shields.io/badge/Windows%20%7C%20Linux%20%7C%20Docker-444?style=for-the-badge)



### Turn gigapixel drone thermal orthomosaics and raw IR frames into geo-referenced, module-mapped, operator-reviewed defect reports, on a workstation or in hosted production.



**🛰️ Orthomosaic / Raw IR &nbsp;➜&nbsp; 🎯 Detect &nbsp;➜&nbsp; 🧩 Map to Modules &nbsp;➜&nbsp; 🧑‍🔬 Review &nbsp;➜&nbsp; 📦 Report &nbsp;➜&nbsp; 🔁 Retrain**



[Why](#-why-this-project-exists) · [Overview](#overview) · [Features](#core-features) · [Workflow](#how-it-works) · [Architecture](#architecture) · [Quick Start](#quick-start) · [Security](#hosted-deployment--security) · [Docs](#documentation) · [Scope](#scope--boundaries)



</div>



---



## Overview



**HelioRise** is an inspection workstation for utility-scale solar O&M teams and thermography analysts. It takes drone infrared surveys (gigapixel orthomosaics or raw IR frames) and produces **geo-referenced, module-mapped, human-reviewed defect records**, then feeds every correction back into model training.



A FastAPI backend, a browser UI (**HelioRise**), isolated inference and training workers, and an optional MCP server cover the whole loop in one product: **detect, review, correct, retrain, report**.



| | |

| --- | --- |

| **Detector** | YOLO26-OBB (oriented boxes), 41-class thermal defect taxonomy, optional YOLOE-26 visual-prompt second pass |

| **Inputs** | Thermal orthomosaic GeoTIFFs, raw IR frames (incl. FLIR and DJI formats), module footprints (GeoJSON / GeoPackage / Shapefile) |

| **Outputs** | GeoJSON, KML, annotated image ZIPs, project JSON/CSV reports, ONNX models |

| **Runs on** | Windows desktop, prebuilt `.exe`, or multi-service Docker (CPU, CUDA, DirectML) |

| **Design stance** | AI proposes, a human decides; nothing mutates a label without explicit approval |



### The problems it addresses



| Bottleneck in aerial PV thermography | Approach here |

| --- | --- |

| Gigapixel orthomosaics exhaust memory; axis-aligned boxes blur rotated modules | Windowed GeoTIFF streaming with oriented boxes, then Geo-NMS and tile-spanning stitching |

| Raw frames and orthomosaics each trade accuracy against geolocation | Three workflows: orthomosaic only, raw-primary with orthomosaic gap-fill, standalone raw batches |

| Detections without module IDs leave technicians guessing | Automatic association with module footprints in the orthomosaic CRS |

| Generic AI chat has no link to what the analyst is looking at | Linked VLM review of the exact selected issue, suggestion-only |

| Training data is labelled for different defect subsets | Folder-level partial-label supervision, so datasets merge without relabelling |

| Desktop scripts do not scale to teams | Hosted mode with JWT/OIDC, RBAC, rate limiting, cloud storage and separate workers |



## Core Features



> Oriented-box detection on thermal imagery is common. The value of this project is in the pipeline around the detector.



<table>

<tr>

<td width="50%" valign="top">



#### Train on the data you already have

- **Partial-label supervision:** each dataset folder declares the classes it labels and those confirmed absent; unlabelled classes receive no training signal from it.

- **Technology-aware taxonomy:** Poly/c-Si, Thin-Film, Mixed and Other sites map onto the right classes automatically.

- **Make Dataset builder:** reviewed detections, GeoJSON/QGIS issue markings and orthomosaic tiles become YOLO-OBB datasets with geo-referenced tiles.

- **Hard negatives and sequential fine-tuning** with replay banks.

- **Site-aware VLM corpus:** captures strictly positive (confirmed) examples incrementally across multiple sites, with deterministic site and scan IDs and no folder renaming; rejections stay tracked but never enter the training corpus.

- **Shared GPU admission:** VLM training and review are admitted through one durable accelerator queue so they do not fight over the GPU.

- **Preflight Gate:** blocks train/validation duplicate leakage and writes a receipt per run.

- **Label Inspector and Tile Annotator** for in-app label repair; **ONNX export** for CPU, CUDA and DirectML.



#### Review with a human in control

- Filter by status, class, confidence or text; confirm, reject, reclassify and rotate boxes; inspect native-resolution tiles.

- **Module association** shows which physical panel failed.

- **Linked VLM review** inspects a 20%-padded crop of the selected issue (e.g. Qwen3-VL via Ollama) with optional IEC TS 62446-3 and site-rule context, and only suggests.

- **VLM pattern review:** type a keep/reject rule, review detections 16 at a time and approve only verified exclusions. Excluded boxes stay recoverable and are not used as training negatives.

- **Multi-scan reconciliation:** compare a run with a previous scan's vectors, with a choice of retention policy (off by default).

- **Calibrated confidence:** scored batches produce per-class accuracy reports, training repeat boosts and a calibrated confidence in GeoJSON exports.



</td>

<td width="50%" valign="top">



#### Find what one pass would miss

- **Large-raster handling:** windowed streaming, Geo-NMS and cross-tile stitching.

- **Hybrid missed-defect pipeline:** high-confidence pass, low-confidence pass with radiometric delta-T and row-profile scanning (string hot, short circuit, tracker, combiner box).

- **3-2-1 multi-frame triangulation:** 3+ overlapping frames confirm a defect, 2 flag it for QA, single sightings are re-examined rather than dropped.

- **Missed-detection diagnostics** explain why a defect was missed and whether it is visible in the raw frame.

- **VLM Macro Scanner:** a time-budgeted search for string, tracker, table and combiner-box faults.

- **VLM Micro Scanner:** screens native-resolution tiles for missed module-level issues. Enable it in Modules & Connectors; it will not run while training is queued or active, and every proposal needs approval.

- **Optional YOLOE-26 Pass 2:** a full-orthomosaic sweep with thermal **visual prompts** (never text prompts), selected from delta-T-aware exemplars and filtered by layout-agnostic false-positive gates. It is lazy-loaded, so it uses no RAM or VRAM when disabled.

- **Raw-class provenance:** the detector's original class is recorded before consolidation, so reviewers and the VLM can see what YOLO actually predicted.



#### Deploy and automate

- **Desktop or server:** Windows launcher, prebuilt `.exe`, or Docker with separate API, inference and training workers.

- **MCP server and AI Co-Pilot** expose projects, datasets, jobs and review actions to MCP clients, with explicit confirmation on every change.

- **Plug-and-play connectors:** a lazy-loaded registry with circuit-breaker isolation, persistence and webhooks lets optional modules be switched on without touching the core pipeline.

- **Project maintenance:** authenticated, project-root-only file operations shared by the REST API and MCP.

- **Exports:** GeoJSON, KML, annotated image ZIPs and project JSON/CSV reports.

- **QGIS / plugin API:** manifest, upload, detect, review hand-back and GeoJSON endpoints under `/api/v1/plugin/`, with SenseHawk-format handoff. The QGIS plugin itself is distributed separately.

- **Resume interrupted runs:** re-queue interrupted, failed or cancelled jobs; batch folders skip completed sites.



</td>

</tr>

</table>



## How It Works



```mermaid

flowchart LR

    A["Import<br/>Ortho / Raw IR"] --> B["Tile and stream<br/>windowed GeoTIFF"]

    B --> C["Detect<br/>YOLO26-OBB"]

    C --> D["Geo-NMS<br/>and stitching"]

    D --> E["Module<br/>association"]

    E --> F["Review<br/>and Linked VLM"]

    F --> G["Reports<br/>GeoJSON, CSV, ZIP"]

    F -- "rejects and misses" --> H["Hard negatives<br/>and annotation"]

    H --> I["Train and export ONNX"]

    I --> C

```



## Architecture



```mermaid

flowchart LR

    UI["Browser UI (HelioRise)<br/>Projects, Annotate, Train, Detect and VLM"] --> API["FastAPI app<br/>Auth and RBAC gateway"]

    MCP["MCP server<br/>Co-Pilot and automation"] --> API

    API --> DB[("SQLite store<br/>and artifact ledger")]

    API --> Obj["Object storage<br/>local, s3://, gs://"]

    API --> Inf["Isolated inference worker<br/>tiled GeoTIFF / raw IR, Geo-NMS"]

    API --> Trn["Isolated training worker<br/>YOLO26-OBB, hard negatives"]

```



### 41-class thermal taxonomy

Supports **Poly / Crystalline Silicon**, **Thin-Film** (inapplicable hotspot and bypass-diode classes are suppressed automatically), **Mixed** and **Other / Unknown** sites, with IEC-aligned advisory guidance.



### Hosted deployment & security

Setting `SOLARPV_DEPLOY_MODE=hosted` enforces host allowlists, `SOLARPV_DATA_ROOT` path-jailing, static bearer tokens or **JWT / OIDC JWKS** with `viewer`, `reviewer`, `operator` and `admin` roles, audit logging, sliding-window rate limiting, and `s3://` / `gs://` staging with presigned URLs. `SOLARPV_INFERENCE_ONLY=1` locks a deployment to inference.



## Quick Start



### Option A: Windows desktop launcher *(recommended for workstations)*



1. **Clone** this repository or extract the release archive.

2. **Run** `Launch_Solar_PV_Thermography_Detection_App.bat`. It creates the local virtual environment, initializes storage, and opens the browser UI.

3. **Install optional capabilities** only if needed:



| Installer | Adds |

| --- | --- |

| `Install_Training_Components.bat` | YOLO26-OBB training dependencies |

| `Install_Advanced_Localization_Components.bat` | Advanced raw-to-orthomosaic registration components |

| `Install_Module_Vector_Components.bat` | Shapefile / GeoPackage module-footprint support |

| `Install_MCP_Components.bat` | MCP server integration |

| `Install_ONNX_DirectML_Components.bat` | DirectML GPU inference (Windows) |

| `Install_ONNX_CUDA_Components.bat` | NVIDIA CUDA inference (TensorRT is intentionally not installed) |



> [!NOTE]

> Model weights and project datasets are not committed to this repository.



### Option B: Multi-Service Docker *(hosted production)*



Run the API, inference worker and training worker as separate containers sharing a persistent volume:



```bash

docker compose -f docker-compose.multi.yml up --build

```



For local development overrides (hot-mounted source, relaxed rate limits, Co-Pilot enabled):



```bash

docker compose -f docker-compose.multi.yml -f docker-compose.dev.yml up --build

```



On Windows, `Start_Hosted_Docker.bat` and `Stop_Hosted_Docker.bat` start and stop the hosted Docker stack. Copy `.env.example` to `.env` and set a token before startup (never commit `.env`). Additional compose overlays are included for HTTPS, GPU and a detached inference worker: `docker-compose.https.yml`, `docker-compose.gpu.yml`, `docker-compose.gpu-worker.yml` and `docker-compose.inference-worker.yml`.



See [HOSTED_DEPLOYMENT.md](HOSTED_DEPLOYMENT.md) for the required environment variables: `SOLARPV_DATA_ROOT`, `SOLARPV_ALLOWED_HOSTS`, and `SOLARPV_API_TOKEN` / `SOLARPV_JWT_SECRET` / `SOLARPV_JWT_JWKS_URL`.



### Option C: Prebuilt Windows `.exe` *(no Python needed)*



Each build of the [**Build Windows EXE**](.github/workflows/build-windows-exe.yml) workflow produces a standalone `SolarPV_Thermography_App.exe` folder (PyInstaller, `SolarPV.spec`):



1. Open the repository's **Actions** tab → **Build Windows EXE** → **Run workflow** (or push a `v*` tag to publish it as a **Release** asset).

2. Download the `SolarPV_Thermography_App_win64` artifact, unzip it and run `SolarPV_Thermography_App.exe`.



The CI build bundles inference, raster, image, vector and MCP support; YOLO training (`torch`) is not bundled. To build locally instead, run `Build_Windows_EXE.bat`.



## Documentation



| 📄 Document | 🎯 Purpose |

| --- | --- |

| [CHANGELOG.md](CHANGELOG.md) | Release line summary |

| [STATUS.md](STATUS.md) | Current implementation and validation boundaries |

| [HOSTED_DEPLOYMENT.md](HOSTED_DEPLOYMENT.md) | Hosted-mode configuration, auth and security requirements |

| [TRAINING_QUICKSTART.md](TRAINING_QUICKSTART.md) | Dataset preparation and YOLO26-OBB training guide |

| [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md) | GPU/CPU tuning and diagnostics |

| [docs/MCP_COPILOT.md](docs/MCP_COPILOT.md) | MCP server and Co-Pilot setup |

| [docs/VLM_REVIEW.md](docs/VLM_REVIEW.md) | Linked VLM pattern review workflow |

| [docs/CP0290_VLM_MICRO_VALIDATION.md](docs/CP0290_VLM_MICRO_VALIDATION.md) | Micro Scanner test coverage and pending checks |

| [docs/CLOUD_HOSTING_QUICKSTART.md](docs/CLOUD_HOSTING_QUICKSTART.md) | Cloud hosting quickstart |

| [docs/DETACHED_INFERENCE_DEPLOYMENT.md](docs/DETACHED_INFERENCE_DEPLOYMENT.md) | Detached inference worker deployment |

| [docs/MULTIBAND_ONNX.md](docs/MULTIBAND_ONNX.md) | Multi-band ONNX raster input |

| [docs/AI_TRAINING_ADVISOR.md](docs/AI_TRAINING_ADVISOR.md) | AI training advisor |

| [docs/README.md](docs/README.md) | Full documentation index and archived logs |



## Scope & Boundaries



- Inference uses the canonical **41-class thermal taxonomy** with **three-channel** model input by default.

- Separately exported **4–6 channel** float32 ONNX OBB models are supported through a JSON metadata sidecar (see [docs/MULTIBAND_ONNX.md](docs/MULTIBAND_ONNX.md)). Training multi-band models is not supported, and multispectral accuracy is not certified.

- **ONNX CUDA** and **DirectML** acceleration are optional. **TensorRT** is not installed by the default dependency scripts.

- Historical audits and per-increment logs under `docs/history/` are kept for traceability and are superseded by the current source and top-level docs.



> [!NOTE]

> The VLM Micro Scanner is tested with a simulated provider; live model inference is still pending.

>

> This is an audit build. See [validation status](STATUS.md) and the [audit handover](docs/AUDIT_HANDOVER.md) for verification coverage and remaining hardware checks.



---



<div align="center">



**Built with ☀️ by [Sharath J Rao](https://github.com/Sharath-J-Rao)** · v2.13.0.41



</div>

