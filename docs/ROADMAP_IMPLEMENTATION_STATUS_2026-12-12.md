# SolarPV implementation roadmap status

Audit date: 12 December 2026. Source baseline: attached v2.1.10.46 archive.

This is an implementation status record, not production certification. Statuses reflect source inspection and tests executed in this increment. External hardware, cloud, multi-user, and real-site acceptance remain unverified.

## Implemented in this increment

- Extracted API request models to `thermoai/schemas.py` and settings/UI-state routes to `thermoai/routes/settings.py`, with dependencies injected by the app composition layer.
- Extracted the headless worker host/decorator shim to `thermoai/worker_host.py`. This is an initial seam only; both worker entry paths still initialize through `create_app()`.
- Added bounded cleanup for expired chunk-upload sessions and crash-abandoned partial assemblies. Cleanup rejects linked and malformed paths.
- Fixed the undefined palette reference that prevented raster tile reads and several downstream image workflows.
- Fixed Windows SQLite restore/preflight cleanup by closing connections before deleting/replacing database sidecars.
- Enforced exclusive hosted listener binding on Windows and corrected source/version/UI regression checks.
- Corrected ONNX regression coverage to check the documented NMS-free output contract (`max_det × 7`) instead of comparing it with the incompatible raw eager output tensor.

## Roadmap status

| # | Item | Status | Evidence / remaining work |
|---|---|---|---|
| 1 | API modularization | Partial | Schemas and settings routes extracted; `api.py` remains 3,812 lines (down from 4,084 in the archive). Detection/training orchestration, job lifecycle, config/dependencies, executor/store boundaries remain. |
| 2 | Independent workers | Partial | Headless host extracted, but `worker_runtime.py` and `run_training_worker.py` still import/call `api.create_app()`. |
| 3 | Raster infrastructure | Partial | Thread-local map-reader cache and bounded inference readers already exist; palette read defect fixed. Large-raster, process-safety, concurrent memory and hardware qualification remain. Model input remains three-channel uint8. |
| 4 | Hosted upload reliability | Partial | Digest, readability, size and chunk validation already exist; stale/incomplete upload cleanup added. Resume semantics, explicit ordering, interrupted transfer recovery, quotas and concurrency stress remain. |
| 5 | Geospatial/tile correctness | Partial | Outer-edge tolerance and tile deduplication exist with unit coverage. Rotated/aligned reference-raster validation and known-site datasets remain. |
| 6 | Filesystem/path security | Partial | Root/path and symlink checks exist; upload cleanup now rechecks linked paths. Windows symlink acceptance was skipped where privilege was unavailable; tenant isolation is future work. |
| 7 | Regression baseline | Partial | Full suite rerun is recorded below after completion. Windows/GPU/real-site performance certification remains external. |
| 8 | Multi-service Docker | Pending | Compose remains one hosted service; no durable broker or independently dispatched worker topology. |
| 9 | Hosted identity/RBAC | Pending | Static bearer token and host/data-root guards only; OIDC/JWT/tenant/user isolation absent. |
| 10 | Cloud object storage | Pending | Local filesystem storage only; S3/GCS and multipart cloud transfers absent. |
| 11 | Persistent job/result database | Partial | SQLite jobs, results, migrations and backup/restore exist; hosted multi-tenant database and restart-safe distributed worker dispatch remain. |
| 12 | Directory indexing | Partial | Recursive dataset construction exists; efficient incremental indexing and change tracking do not. |
| 13 | Geo-NMS/camera pose | Partial | Pose-gated geospatial suppression exists; broad camera-pose and overlapping-footprint validation remains. |
| 14 | Multi-view consensus | Partial | Distinct-frame consensus exists; reference-dataset precision/recall acceptance remains. |
| 15 | Hard-negative mining | Partial | Reviewer-approved negative export exists; controlled retraining and measured leakage-safe gains remain. |
| 16 | Thermal normalization | Partial | Shared contrast profiles exist; sensor/radiometric normalization and cross-condition evaluation remain. |
| 17 | Accuracy/GSD validation | Partial | GSD tracking/warnings exist; representative benchmark and published metrics are absent. |
| 18 | Training pipeline | Partial | Existing worker/training pipeline retained; decoupling, durable config/version/metrics, cancellation/recovery validation remain. |
| 19 | Review UI | Partial | Review UI/API and persisted decisions exist; full user identity, review export and acceptance remain. |
| 20 | XYZ map viewer | Partial | Native XYZ viewer and detection overlays exist; broader layer/filter synchronization remains. |
| 21 | Results/reporting | Partial | Pagination, exports and summaries exist; persistent history/comparison and downloadable reports remain. |
| 22 | Windows acceptance | Partial | Unit tests ran on Windows; supported clean-install, multiprocessing, long-run, GPU and shutdown acceptance remain. |
| 23 | CUDA/NVIDIA | Pending | No supported NVIDIA hardware validation or throughput benchmark performed. |
| 24 | Large-site stress | Pending | No large real-site dataset stress run performed. |
| 25 | Operations/reliability | Partial | Structured logs, basic metrics/health, backups and CI exist; tracing, alerting, DR, deployment rollback and CI matrix remain. |
| 26 | MCP Co-Pilot | Planned | Separate future deliverable. |
| 27 | AI-controlled training | Planned | Separate future deliverable from MCP Co-Pilot. |

## Validation

Full regression suite: `python -m pytest -q` → **278 passed, 6 skipped** (62.24 seconds). `python -m compileall -q thermoai run_api.py run_training_worker.py` and `git diff --check` passed. Windows Rasterio emitted `0xc0000139` fatal-exception diagnostic traces during tests, even when pytest continued; the installed Rasterio/GDAL native runtime needs clean-environment qualification. Passing unit tests do not certify production behavior.

## Token usage visibility

The current runtime exposes no session or weekly token counters for this thread. No numerical usage estimate is recorded because it would be misleading.


