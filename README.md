<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:FF5722,50:FF9800,100:FFC107&height=190&section=header&text=Solar%20PV%20Thermography%20Detection&fontSize=40&fontColor=ffffff&fontAlignY=38&desc=Drone%20IR%20%E2%86%92%20Geo-referenced%20Defects%20%E2%86%92%20Reviewed%20Reports&descSize=17&descAlignY=60" alt="Solar PV Thermography Detection" width="100%"/>

![Release](https://img.shields.io/badge/release-v2.9.67.2-orange?style=for-the-badge)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
![Detector](https://img.shields.io/badge/Detector-YOLO26--OBB-FF5722?style=for-the-badge)
![Classes](https://img.shields.io/badge/Taxonomy-41%20defect%20classes-8E24AA?style=for-the-badge)
[![Docker](https://img.shields.io/badge/Deploy-Docker%20Multi--Service-2496ED?style=for-the-badge&logo=docker&logoColor=white)](docker-compose.multi.yml)
[![MCP](https://img.shields.io/badge/AI-MCP%20%26%20Linked%20VLM-7C3AED?style=for-the-badge)](docs/MCP_COPILOT.md)
![Platform](https://img.shields.io/badge/Windows%20%7C%20Linux%20%7C%20Docker-444?style=for-the-badge)

### Turn gigapixel drone thermal orthomosaics and raw IR frames into geo-referenced, module-mapped, operator-reviewed defect reports, on a workstation or in hosted production.

**🛰️ Orthomosaic / Raw IR &nbsp;➜&nbsp; 🎯 Detect &nbsp;➜&nbsp; 🧩 Map to Modules &nbsp;➜&nbsp; 🧑‍🔬 Review &nbsp;➜&nbsp; 📦 Report &nbsp;➜&nbsp; 🔁 Retrain**

[Why](#-why-this-project-exists) · [Features](#-major-features) · [Workflow](#-end-to-end-workflow) · [Architecture](#-architecture) · [Capabilities](#-key-capabilities) · [Quick Start](#-quick-start) · [Docs](#-documentation) · [Scope](#-scope--boundaries)

</div>

---

## 🔆 What Is This?

**Solar PV Thermography Detection** is a full-stack inspection workstation for utility-scale solar O&M teams and thermography analysts. A FastAPI backend, a browser-based UI (**HelioRise**), isolated inference and training workers, and an optional MCP server work together so that one team can **detect, review, correct, retrain and report** without leaving the app.

It is built around one idea: **an AI detection is only useful when a human can verify it, trace it to a physical module and feed the correction back into the model.**

## 🧰 Major Features

> Oriented-box (OBB) detection on thermal imagery is common, and many tools do it. This project's value is in what surrounds the detector: training from messy real-world labels, recovering defects the detector misses, and keeping a human in control from first detection to retrained model.

### 🏋️ Train on whatever labelled data you already have
- **Partial-label (folder-level) supervision.** Each dataset folder declares which classes it actually labels and which are confirmed absent. Classes a folder never labelled receive **no** training signal from it, so datasets annotated for different defect subsets can be merged without relabelling or teaching the model that unlabelled defects are "background".
- **Technology-aware class mapping.** One 41-class taxonomy spans Poly/c-Si, Thin-Film, Mixed and Other sites; each site type maps onto the right classes automatically.
- **Make Dataset builder.** Turns reviewed detections, GeoJSON issue markings (including QGIS vector exports) and orthomosaic tiles into YOLO-OBB datasets, with geo-referenced tiles and a manifest that preserves which tiles belong to the same physical defect.
- **Hard-negative mining and sequential fine-tuning.** Rejected detections become negatives; class-by-class fine-tuning uses replay banks so new classes don't erase old ones.
- **Leakage guard.** A fail-closed **Preflight Gate** blocks runs where training and validation images are byte-identical, and writes a `preflight_receipt.json` per run. Label Inspector and a Tile Annotator let you fix labels in-app.
- **Export** to ONNX (CPU, CUDA or DirectML) plus dataset and run `.zip` packages.

### 🔎 Find what a single pass would miss
- **Large-raster handling.** Gigapixel GeoTIFFs are streamed window by window, with **Geo-NMS** merging duplicates in map space and **stitching** joining defects that cross tile borders into one finding.
- **Three input workflows:** orthomosaic only; raw IR frames as primary with orthomosaic gap-fill; or standalone raw batches.
- **Hybrid missed-defect pipeline.** A high-confidence pass is accepted directly; a low-confidence pass with radiometric delta-T and a row-profile scanner recovers faint hotspots and whole-row anomalies (string hot, short circuit, tracker, combiner box). **3-2-1 multi-frame triangulation** confirms a defect seen in 3+ overlapping frames, flags 2 for QA, and re-examines single-frame sightings rather than dropping them.
- **Missed-detection diagnostics** explain why something was missed and check whether it is visible in the raw frame.

### 🧑‍🔬 Review with a human in control
- **Detection Review** with filters, confirm/reject/reclassify, editable rotated boxes and native-resolution tile viewing; **automatic module association** from GeoJSON, GeoPackage or Shapefile footprints.
- **Linked VLM Review.** A vision-language model (e.g. Qwen3-VL via Ollama) inspects the 20%-padded crop of the exact issue you select, with optional IEC TS 62446-3 and site-rule context. It only suggests: no label changes without your approval.
- **Exports:** GeoJSON, KML, annotated image ZIPs, and project JSON/CSV reports.

### 🚀 Deploy it your way
- **Desktop:** Windows launcher or prebuilt `.exe`. **Server:** multi-service Docker with separate API, inference and training workers, and an inference-only lock.
- **Hosted security:** JWT / OIDC, four RBAC roles, rate limiting, path-jailing, audit logs and `s3://` / `gs://` staging.
- **MCP server and AI Co-Pilot** for automation, with explicit confirmation on every change.

## 🔄 End-to-End Workflow

```mermaid
flowchart LR
    A["🛰️ Import<br/>Ortho / Raw IR"] --> B["🧱 Tile & Stream<br/>windowed GeoTIFF"]
    B --> C["🎯 YOLO26-OBB<br/>41 classes"]
    C --> D["🗺️ Geo-NMS<br/>+ stitching"]
    D --> E["🧩 Module<br/>association"]
    E --> F["🧑‍🔬 Review<br/>+ Linked VLM"]
    F --> G["📦 Reports<br/>GeoJSON · CSV · ZIP · PDF"]
    F -- "rejects & misses" --> H["🔁 Hard negatives<br/>+ annotation"]
    H --> I["🏋️ Train & export ONNX"]
    I --> C
```

## 💡 Why This Project Exists

Utility-scale solar O&M teams and thermography analysts keep hitting the same bottlenecks when inspecting aerial infrared surveys. This app targets each one directly:

| 🧱 Pain point in traditional PV thermography | ✅ How this app solves it |
| --- | --- |
| **Gigapixel orthomosaics crash RAM**, or lose rotated module alignment in axis-aligned boxes | Streams large GeoTIFFs **window by window** with **YOLO26-OBB** (41 canonical PV defect classes), then deduplicates across tiles using **Geo-NMS** and tile-spanning stitching |
| **Raw thermal frames vs. orthomosaic seam artifacts** force an accuracy-vs-geolocalization tradeoff | Supports **3 workflows**: orthomosaic-only, **raw images primary + orthomosaic gap-fill** (with camera pose/calibration support), and standalone raw-image batches |
| **Detections without module IDs** leave technicians guessing which physical panel failed | **Automatic PV module association** overlays GeoJSON / GeoPackage / Shapefile module footprints in the orthomosaic CRS |
| **Blind AI / VLM chats** have no link to what you are actually looking at | **Linked VLM Review** loads the **20%-padded thermal crop** of whichever issue you click, and never changes labels without explicit approval |
| **Desktop-only scripts don't scale** to team or cloud deployments | **Hosted Mode** with **JWT / OIDC JWKS**, **RBAC**, **sliding-window rate limiting**, **S3 (`s3://`) and GCS (`gs://`)** object staging and presigning, and **multi-service Docker** (`api`, `inference-worker`, `training-worker`) |
| **Retraining needs manual dataset wrangling** | Built-in **Tile Annotator**, **Make Dataset** builder, **Hard-Negative Mining** from rejected detections, **Training Worker**, and **ONNX** export |

## 🧭 Architecture

```mermaid
flowchart LR
    UI["🖥️ Browser UI<br/>Projects · Annotate · Train · Detect & Linked VLM"] --> API["⚙️ FastAPI App<br/>Auth / RBAC Gateway"]
    MCP["🤖 MCP Server<br/>Co-Pilot & Automation"] --> API
    API --> DB[("🗄️ SQLite Store<br/>& Artifact Ledger")]
    API --> Obj["☁️ Object Storage<br/>Local · s3:// · gs://"]
    API --> Inf["🎯 Isolated Inference Worker<br/>Tiled GeoTIFF / Raw IR + Geo-NMS"]
    API --> Trn["🏋️ Isolated Training Worker<br/>YOLO26-OBB + Hard Negatives"]
```

## ✨ Key Capabilities

<table>
<tr>
<td width="50%" valign="top">

### 🌡️ 41-Class Thermal Taxonomy
Supports **Poly / Crystalline Silicon**, **Thin-Film** (automatically suppresses inapplicable hotspot and bypass-diode classes), **Mixed**, and **Other / Unknown** sites, with IEC-aligned advisory guidance.

### 🗺️ Interactive Review & XYZ Map
Filter by status, class, confidence or text search. Confirm, reject or reclassify boxes, rotate OBBs, and inspect native-resolution tiles. Export **GeoJSON**, **annotated image ZIPs**, and **project-level JSON/CSV reports**.

### 🔬 Linked VLM Helper
Click any detection box or table row in the Detection Review window to inspect its 20%-padded thermal crop and ask the VLM about that exact issue or about recurring site patterns.

</td>
<td width="50%" valign="top">

### 🔐 Hosted Security & Cloud Storage
Optional `SOLARPV_DEPLOY_MODE=hosted` enforces host allowlists, `SOLARPV_DATA_ROOT` path-jailing, static bearer tokens or **JWT / OIDC JWKS** (`viewer`, `reviewer`, `operator`, `admin` RBAC), audit logging, rate limiting, and `s3://` / `gs://` staging with presigned URLs.

### 🔌 MCP Server Integration
Exposes project, dataset, job, queue, storage, detection review and Co-Pilot workflows to MCP clients, with explicit confirmation for mutating actions.

</td>
</tr>
</table>

## 🚀 Quick Start

### 🪟 Option A: Windows Desktop Launcher *(recommended for local workstations)*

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

### 🐳 Option B: Multi-Service Docker *(hosted production)*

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

### 📦 Option C: Prebuilt Windows `.exe` *(no Python needed)*

Each build of the [**Build Windows EXE**](.github/workflows/build-windows-exe.yml) workflow produces a standalone `SolarPV_Thermography_App.exe` folder (PyInstaller, `SolarPV.spec`):

1. Open the repository's **Actions** tab → **Build Windows EXE** → **Run workflow** (or push a `v*` tag to publish it as a **Release** asset).
2. Download the `SolarPV_Thermography_App_win64` artifact, unzip it and run `SolarPV_Thermography_App.exe`.

The CI build bundles inference, raster, image, vector and MCP support; YOLO training (`torch`) is not bundled. To build locally instead, run `Build_Windows_EXE.bat`.

## 📚 Documentation

| 📄 Document | 🎯 Purpose |
| --- | --- |
| [CHANGELOG.md](CHANGELOG.md) | Release line summary |
| [STATUS.md](STATUS.md) | Current implementation and validation boundaries |
| [HOSTED_DEPLOYMENT.md](HOSTED_DEPLOYMENT.md) | Hosted-mode configuration, auth and security requirements |
| [TRAINING_QUICKSTART.md](TRAINING_QUICKSTART.md) | Dataset preparation and YOLO26-OBB training guide |
| [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md) | GPU/CPU tuning and diagnostics |
| [docs/MCP_COPILOT.md](docs/MCP_COPILOT.md) | MCP server and Co-Pilot setup |
| [docs/VLM_REVIEW.md](docs/VLM_REVIEW.md) | Linked VLM pattern review workflow |
| [docs/CLOUD_HOSTING_QUICKSTART.md](docs/CLOUD_HOSTING_QUICKSTART.md) | Cloud hosting quickstart |
| [docs/DETACHED_INFERENCE_DEPLOYMENT.md](docs/DETACHED_INFERENCE_DEPLOYMENT.md) | Detached inference worker deployment |
| [docs/MULTIBAND_ONNX.md](docs/MULTIBAND_ONNX.md) | Multi-band ONNX raster input |
| [docs/AI_TRAINING_ADVISOR.md](docs/AI_TRAINING_ADVISOR.md) | AI training advisor |
| [docs/README.md](docs/README.md) | Full documentation index and archived logs |

## 🎯 Scope & Boundaries

- Inference uses the canonical **41-class thermal taxonomy** with **three-channel** model input by default.
- Separately exported **4–6 channel** float32 ONNX OBB models are supported through a JSON metadata sidecar (see [docs/MULTIBAND_ONNX.md](docs/MULTIBAND_ONNX.md)). Training multi-band models is not supported, and multispectral accuracy is not certified.
- **ONNX CUDA** and **DirectML** acceleration are optional. **TensorRT** is not installed by the default dependency scripts.
- Historical audits and per-increment logs under `docs/history/` are kept for traceability and are superseded by the current source and top-level docs.

> [!NOTE]
> Validation status (v2.9.67.2, Python 3.13 Linux): `697 passed, 9 skipped, 57 failed`. The failures are legacy contract tests that assert strings from the pre-HelioRise single-file UI (`thermoai/web/index.html` is now a compiled bundle) plus two tests tied to earlier VLM crop/template behaviour; they need updating to the new UI. The backend starts and passes its health check. The raw-primary + orthomosaic gap-fill workflow remains pending end-to-end validation on representative field imagery. See [STATUS.md](STATUS.md) and [docs/AUDIT_HANDOVER.md](docs/AUDIT_HANDOVER.md).

---

<div align="center">

**Built with ☀️ by [Sharath J Rao](https://github.com/Sharath-J-Rao)** · v2.9.67.2

</div>
