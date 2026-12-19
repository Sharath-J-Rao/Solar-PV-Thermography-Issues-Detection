# Multidiscipline source audit — v2.1.10.71

**Review type:** AI-assisted, multi-discipline engineering review. This is not a human sign-off and no external engineers were engaged. Review lenses are modelled on the review criteria used by senior specialists in computer vision/thermography, PyTorch/GPU systems, geospatial/raster engineering, backend/concurrency, application security, Windows deployment, QA/reliability and software architecture.

## Scope and method

- Enumerated and AST-parsed all in-scope Python source files: **139 files, 0 parse errors**.
- Ran Python compilation across the app package, test modules and primary entrypoints.
- Scanned Python AST dictionary literals for duplicate constant keys: **0 findings**.
- Ran focused regression selections across request routing, backup/restore, job reservation, inference composition, worker lifecycle, training controls/metrics, raster caching, OBB tiling/Geo-NMS, calibration, hosted security, Co-Pilot cleanup, MCP and chunked uploads.
- Deep-flow review focused on `thermoai/api.py`, `inference_job_runner.py`, `worker_runtime.py`, `inference_worker.py`, `inference_adapter_cache.py`, `routes/chunked_uploads.py`, `store.py`, training settings/metrics and filesystem/worker cleanup boundaries.
- Reviewed release/version integrity and hosted deployment documentation.

Static parsing and tests provide broad executable coverage; they do not prove the absence of every defect. The user requested a "team of experts with 10 years of experience"; an actual human team cannot be assembled from this chat, so this audit is explicitly represented as AI-assisted multi-discipline review rather than human expert certification.

## Findings resolved in v2.1.10.71

### Backend/API and concurrency

**High — factory-local Request annotations misclassified.** The API factory lazily imports FastAPI/Starlette to keep the headless worker lightweight. With postponed annotations, a local `Request` annotation was stored as a string and FastAPI evaluated it against module globals, treating the request object as a query parameter. Backup restore returned HTTP 422 before its safety validation; integration status and streamed attachment upload had the same latent failure. The affected handlers now bind the concrete local `Request` type before route registration. Regression coverage verifies integrations and raw attachment streaming; backup/restore regressions pass.

**High — accelerator check-then-reserve race.** Training/inference start and ONNX export could observe an idle state concurrently. Job creation now occurs under a shared API dispatch guard; SQLite's immediate transaction remains the durable cross-process exclusion for training versus inference jobs. ONNX export rechecks active jobs after acquiring its locks and holds the process-local reservation through export. A failed training request now releases the training launch lock even if rejection occurs before a job row/supervisor is created. Cross-process coordination with ONNX export is still a single-API-process assumption and is listed as a production scaling boundary.

### Hosted upload and storage

**High — upload session mutation was only thread-locked.** Separate API processes sharing one local upload directory could race the stable temporary chunk/manifest paths or completion. A per-session OS file lock now coordinates same-host processes; chunk and completion handlers reload and validate the manifest after acquiring the lock. Expiry cleanup also takes the session lock and rechecks activity before removal. Lock files are stored outside the session folder so cleanup can remove a session safely on Windows while the lock descriptor is held. A spawned-process regression verifies lock exclusion and release.

**Scope boundary:** the upload lock coordinates processes on one shared local filesystem. It is not a multi-node/distributed lock and is not a substitute for object-store leases/conditional writes.

### Architecture and resource lifecycle

The inference job execution flow has been separated from API route composition into `InferenceJobRunner`; the persistent child directly creates its SQLite store, settings reader, adapter cache, execution service and headless host. The worker does not import `thermoai.api`, FastAPI or Starlette. The adapter cache reuses a matching model/runtime key, releases the prior model before replacement, clears failed loads and closes its active adapter at worker shutdown. The serial persistent worker avoids repeatedly initializing a large model per detection job.

The adapter cache and module-catalog cache are bounded to one active model and a small catalog set; the worker's single-job-at-a-time execution model avoids multiple duplicate model copies inside that process. Resource behavior under simultaneous separate OS processes remains governed by the durable job reservation and single-host deployment assumptions.

### Release and deployment integrity

Deployment preflight caught a stale generated-dataset version marker (`2.1.10.64`) after the package and launchers advanced. The marker was corrected and active package, dataset, launcher and installer versions now match `2.1.10.71`. README/status and hosted upload docs were updated to reflect the actual code paths and upload limits.

## Specialist review summary

| Review lens | Audit assessment | Remaining acceptance |
|---|---|---|
| Computer vision / thermography | Class-map/calibration and OBB geometry code has focused regression coverage; tile/Geo-NMS flows are bounded and deterministic in covered cases. | Real-site precision/recall, unseen-site generalization, thermal normalization and false-positive analysis require labelled held-out orthomosaics. |
| PyTorch / GPU performance | Live metric snapshots are throttled; CUDA workers are conservatively selected; persistent inference keeps one adapter warm. | Measure RTX 4090 throughput, data wait, GPU utilization, VRAM and AMP numerical/accuracy impact on target hardware. |
| Geospatial / raster | Raster cache, OBB tiling, geospatial NMS and calibration regression selections pass. | Validate rotated/multiband/nodata rasters, huge sites, mosaic boundaries and vector alignment on representative source data. |
| Backend / concurrency | Request injection and accelerator reservation bugs resolved; SQLite job creation arbitrates training vs inference; upload sessions have same-host process locks. | Multi-API-process ONNX-export arbitration, distributed job queues and multi-node state remain open. |
| Security | Existing path-jail, symlink/reparse checks, hosted auth, worker context restrictions and MCP transport hardening are retained; upload cleanup is now lock-aware. | Windows ACL/reparse testing, account identity/RBAC/tenant isolation, CSRF/session hardening and external MCP host security remain open. |
| Windows deployment | Version consistency preflight passes; launcher/installer markers are synchronized. | Installer/update/uninstall, GPU provider installation and worker process-tree behavior must be executed on target Windows. |
| QA / reliability | 106 focused tests pass; 2 MCP SDK tests skip because the SDK is absent. Python compile/AST scans pass. | Full suite, optional MCP SDK suite and deployment-level fault injection still need controlled environments. |
| Architecture | Inference execution and model lifecycle are no longer constructed by API route composition; service boundary tests pass. | Training service extraction, durable broker/object store and independently scalable topology remain future architecture work. |

## Efficiency and precision principles retained

- Avoid per-batch CPU/GPU synchronization for dashboard telemetry; persist live snapshots at a bounded cadence.
- Bound CUDA DataLoader workers and raster reader/prefetch settings rather than spawning unbounded processes/threads.
- Keep one inference adapter resident and release it before switching model/runtime identity.
- Stream large raster assembly to disk and use bounded chunk buffers; do not read a complete orthomosaic into memory.
- Bound hosted upload sessions and reserved staging bytes; expire abandoned sessions and serialize their mutations.
- Preserve thermal class-map/calibration and geometric validation gates. No confidence threshold or detector behavior was relaxed just to increase recall or speed.

## Tooling/environment limitations

- `ruff`, `mypy` and the optional MCP SDK are not installed in this environment; therefore no Ruff/mypy result is claimed, and two official MCP protocol tests are skipped.
- `pip check` reports an unrelated environment conflict: installed `moviepy 2.2.1` requires Pillow below 12 while the audit environment has Pillow 12.3.0. `moviepy` is not listed as a SolarPV dependency; verify the target private environment if unrelated packages are added there.
- No access to the RTX 4090, target Windows machine, real labelled solar-site data or external MCP host was available.
