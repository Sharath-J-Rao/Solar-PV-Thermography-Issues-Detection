<div align="center">

# Solar PV Thermography Detection App

**Turn gigapixel drone thermal orthomosaics and raw IR frames into geo-referenced, module-mapped, operator-reviewed defect reports — locally or in hosted production.**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![YOLO26-OBB](https://img.shields.io/badge/Detector-YOLO26--OBB-FF5722)](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Docker Multi-Service](https://img.shields.io/badge/Deploy-Docker%20Multi--Service-2496ED?logo=docker&logoColor=white)](docker-compose.multi.yml)
[![MCP Ready](https://img.shields.io/badge/AI-MCP%20%26%20Linked%20VLM-7C3AED)](docs/MCP_COPILOT.md)

</div>

---

## Why This Project Exists (The Pain Points It Solves)

Utility-scale solar O&M teams and thermography analysts run into the same bottlenecks when inspecting aerial infrared surveys:

| Pain Point in Traditional PV Thermography | How This App Solves It |
| :--- | :--- |
| **Gigapixel orthomosaics crash RAM** or lose rotated module alignment in axis-aligned boxes | Streams large GeoTIFFs **window-by-window** with **YOLO26-OBB** (41 canonical PV defect classes), then deduplicates across tiles using **Geo-NMS** and tile-spanning stitching |
| **Raw thermal frames vs. orthomosaic seam artifacts** force an accuracy-vs-geolocalization tradeoff | Supports **3 workflows**: Orthomosaic-only, **Raw images primary + orthomosaic gap-fill** (with camera pose/calibration support), and Standalone raw-image batches |
| **Detections without module IDs** leave field technicians guessing which physical panel failed | **Automatic PV Module Association** overlays GeoJSON / GeoPackage / Shapefile module footprints in the orthomosaic CRS |
| **Blind AI / VLM chats** have no link to what you are actually looking at | **Linked VLM Review** inside the Detection Review window automatically loads the **20%-padded thermal crop** of whichever issue you click, and never mutates labels without explicit approval |
| **Desktop-only scripts don't scale** for team or cloud deployments | Supports **Hosted Mode** with **JWT / OIDC JWKS**, **RBAC**, **sliding-window rate limiting**, **S3 (`s3://`) & GCS (`gs://`)** object staging/presigning, and **multi-service Docker** (`api`, `inference-worker`, `training-worker`) |
| **Retraining requires manual dataset wrangling** | Built-in **Tile Annotator**, **Make Dataset** builder, **Hard-Negative Mining** from rejected detections, **Training Worker**, and **ONNX** export |

---

## Architecture Overview

```mermaid
flowchart LR
    UI["Browser UI (Projects · Annotate · Train · Detect & Linked VLM)"] --> API["FastAPI App & Auth/RBAC Gateway"]
    MCP["MCP Server (Co-Pilot & Automation)"] --> API
    API --> DB[("SQLite Store & Artifact Ledger")]
    API --> Obj["Object Storage (Local · s3:// · gs://)"]
    API --> Inf["Isolated Inference Worker (Tiled GeoTIFF / Raw IR + Geo-NMS)"]
    API --> Trn["Isolated Training Worker (YOLO26-OBB + Hard Negatives)"]
```

---

## Key Capabilities

- **41-Class PV Thermal Taxonomy & Technology Modes**: Supports **Poly / Crystalline Silicon**, **Thin-Film** (automatically suppresses inapplicable hotspot/bypass-diode classes), **Mixed**, and **Other / Unknown** sites with IEC-aligned advisory guidance.
- **Interactive Detection Review & XYZ Map**: Filter by status, class, confidence, or text search; confirm/reject/reclassify boxes; rotate OBBs; inspect native-resolution tiles; export **GeoJSON**, **annotated image ZIPs**, and **project-level JSON/CSV reports**.
- **Linked VLM Helper**: Click any detection box or table row in the Detection Review window to inspect its 20%-padded thermal crop and ask the VLM about that exact issue or recurring site patterns.
- **Hosted Security & Cloud Storage**: Optional `SOLARPV_DEPLOY_MODE=hosted` enforces host allowlists, `SOLARPV_DATA_ROOT` path-jailing, static bearer tokens or **JWT / OIDC JWKS** (`viewer`, `reviewer`, `operator`, `admin` RBAC), audit logging, rate limiting, and `s3://` / `gs://` staging & presigned URLs.
- **MCP Server Integration**: Exposes project, dataset, job, queue, storage, detection review, and Co-Pilot workflows to MCP clients with explicit confirmation for mutating actions.

---

## Quick Start

### Option A — Windows Desktop Launcher (Recommended for Local Workstations)

1. Clone this repository or extract the release archive.
2. Run **`Launch_Solar_PV_Thermography_Detection_App.bat`** — it creates the local virtual environment, initializes storage, and opens the browser UI.
3. Install optional capabilities only if needed:
   - **`Install_Training_Components.bat`** — YOLO26-OBB training dependencies.
   - **`Install_Advanced_Localization_Components.bat`** — advanced raw-to-orthomosaic registration components.
   - **`Install_Module_Vector_Components.bat`** — Shapefile / GeoPackage module-footprint support.
   - **`Install_MCP_Components.bat`** — MCP server integration.

> **Note:** Model weights and project datasets are not committed to this repository.

### Option B — Multi-Service Docker (Hosted Production)

Run the API, inference worker, and training worker as separate containers sharing a persistent volume:

```bash
docker compose -f docker-compose.multi.yml up --build
```

For local development overrides (hot-mounted source, relaxed rate limits, Co-Pilot enabled):

```bash
docker compose -f docker-compose.multi.yml -f docker-compose.dev.yml up --build
```

See [Hosted Deployment](HOSTED_DEPLOYMENT.md) for required environment variables (`SOLARPV_DATA_ROOT`, `SOLARPV_ALLOWED_HOSTS`, `SOLARPV_API_TOKEN` / `SOLARPV_JWT_SECRET` / `SOLARPV_JWT_JWKS_URL`).

---

## Documentation

| Document | Purpose |
| :--- | :--- |
| [CHANGELOG.md](CHANGELOG.md) | Release line summary (**2.1.10.70**) |
| [STATUS.md](STATUS.md) | Current implementation & validation boundaries |
| [HOSTED_DEPLOYMENT.md](HOSTED_DEPLOYMENT.md) | Hosted-mode configuration, auth, and security requirements |
| [TRAINING_QUICKSTART.md](TRAINING_QUICKSTART.md) | Dataset preparation and YOLO26-OBB training guide |
| [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md) | GPU/CPU tuning and diagnostics |
| [docs/MCP_COPILOT.md](docs/MCP_COPILOT.md) | MCP server & Co-Pilot setup |
| [docs/VLM_REVIEW.md](docs/VLM_REVIEW.md) | Linked VLM pattern review workflow |
| [docs/README.md](docs/README.md) | Full documentation index & archived logs |

---

## Scope & Boundaries

- Inference uses the canonical **41-class thermal taxonomy** and **three-channel** model input (`RGB` / multi-band reflectance fusion is deferred).
- **ONNX CUDA** and **DirectML** acceleration are optional; **TensorRT** is not installed by the default dependency scripts.
- Historical audits and per-increment logs under `docs/history/` are kept for traceability and are superseded by the current source and top-level docs.
