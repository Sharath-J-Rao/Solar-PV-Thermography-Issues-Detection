> **Active execution queue:** [MASTER_IMPLEMENTATION_REGISTER.md](MASTER_IMPLEMENTATION_REGISTER.md). This supersedes overlapping historical task lists below; retain them as evidence.

# SolarPV audit implementation handover

Baseline commit: `e211854c50aef4cc5b32b833e9360cb01cc47dcc` (main, 2026-12-13).
Latest reconciled commit: `412b116` + follow-up gap closure (2026-12-14).
Audit: `SolarPV_Complete_Code_Audit_v2.1.10.69.4.pdf` (37 findings; user ChatGPT Library).

## Commit `412b116`+ Reconciliation (2026-12-14)

- **Hosted Auth & RBAC (`thermoai/auth.py`)**: JWT + OIDC JWKS (`SOLARPV_JWT_JWKS_URL`), `viewer`/`reviewer`/`operator`/`admin` RBAC, sliding-window rate limiting, audit logging, `GET /api/v1/auth/me`, static `SOLARPV_API_TOKEN` compatibility.
- **Cloud Object Storage (`thermoai/object_storage.py`, `thermoai/routes/storage.py`)**: `s3://`, `gs://`, and path-jailed local storage; `POST /api/v1/storage/head` & `/presign`; remote input staging in `/api/v1/detect`.
- **Geo-NMS (`thermoai/geo_nms.py`)**: Wired into georeferenced orthomosaic inference in `thermoai/inference.py`.
- **Linked VLM Detection UI (`thermoai/web/index.html`, `thermoai/routes/detection_status.py`)**: Docked VLM panel inside Detection Review with live 20%-padded crop preview (`/detections/{id}/crop`) and focused-issue prompt context.
- **Encrypted Email & Gmail OAuth2 (`thermoai/email_delivery.py`, `thermoai/routes/system_integrations.py`)**: Fernet-encrypted `SecretStore` credential persistence, `GET/POST /api/v1/system/email/config`, and `POST /api/v1/system/email/gmail/auth-url` + `/exchange`.
- **Windows Mutex Separation (`Run_Installer_Locked.ps1`)**: Separate `Global\SolarPV.Runtime.<SID>` and `Global\SolarPV.Install.<SID>` mutexes.
- **Multi-Service Docker & Docs (`docker-compose.multi.yml`, `docker-compose.dev.yml`, `HOSTED_DEPLOYMENT.md`, `docs/DETACHED_INFERENCE_DEPLOYMENT.md`)**: `api`, `inference-worker`, and `training-worker --poll-queue` services plus cross-host object-storage/database boundary documentation.

## ACTIVE PRIORITY — Section 7 first (user-directed, 2026-12-14)

This checkpoint takes precedence over historical implementation ordering below. Finish Section 7 (Bloated Implementations, Over-Engineering & Dead Code to Cut) before autonomous workflow or other roadmap implementations. Reconcile pages 10–11 of the original deep audit against current main and the updated audit PDF; manually inspect source line by line and connected callers before changing anything. Do not repeat completed fixes or treat candidate audit areas as confirmed defects.

### 1. Cleanup already implemented

| Component | Status |
|---|---|
| Redundant evidence-root validation | Resolved |
| Unused ONNX adapter cache assignment | Resolved |
| Fake HTTP worker decorators | Removed |
| Redundant worker API initialization | Removed |
| Unused raster helper | Removed |
| Duplicate imports | Partially resolved |
| Unnecessary Co-Pilot second-pass AI calls | Removed |
| Unnecessary SQLite dependency injection | Removed |
| Default grayscale dataset duplication | Disabled |
| Duplicate Windows Python discovery | Removed |
| Historical PDFs bloating active source tree | Archived |
| API modularization — 10 extraction stages | Implemented |
| Extracted router regressions | Several corrected |

Latest source reconciliation: duplicate DETECTION.TileOverlap removed; retention unreachable block already corrected; actual ONNX detector output cache is active; TRAINING.Device and TrainDevice have active override semantics; retain TestingDataFolder for planned independent evaluation. Backup managed-file enumeration deduplicated in 4ed9f1e (13 targeted tests passed). These are source-level findings, not blanket runtime acceptance.

### 2. Remaining cleanup

| Component | Pending work | Priority |
|---|---|---|
| api.py | Remaining oversized functions and duplicated orchestration | High |
| store.py | Database operations and ledger consolidation | High |
| Training | Redundant dataset scans, validation, caching and memory allocations | Critical |
| Make Data | Repeated image decoding, tile generation and unnecessary disk operations | Critical |
| Inference | Redundant preprocessing, array copies and intermediate allocations | Critical |
| Detect & Review | Duplicate processing, result serialization and frontend rendering | High |
| Co-Pilot | Unused tools, repeated context processing and unnecessary AI calls | High |
| Frontend | Unused JavaScript functions, event handlers and settings | High |
| Settings | Obsolete configuration options and unused file paths | High |
| Dependencies | Unnecessary imports and optional dependency isolation | High |
| Worker architecture | Shared functionality and redundant initialization | High |
| Repository-wide dead code | Complete caller and dependency verification | High |

These are remaining audit areas, not individually confirmed defects. Explicit PDF findings still open include Windows launcher boilerplate, historical Markdown bloat, safe SQLite ledger consolidation and hosted Co-Pilot production gating. Preserve historical records and backup compatibility; do not remove active code solely because it looks redundant. P12/P13 and M-01/M-02 remain excluded; Supabase is not required.

### 3. Mandatory implementation sequence

1. Make Data — CPU, RAM and disk efficiency.
2. Training — VRAM, throughput and dataset handling.
3. Inference — GPU memory and detection efficiency.
4. Detect & Review — result handling and exports.
5. Global Settings — unused options and paths.
6. Co-Pilot — simplify tools and orchestration.
7. Shared workers, database and API architecture; close remaining Section 7 findings, including launcher and repository cleanup.
8. Autonomous workflow implementation — only after Section 7 cleanup is complete.
9. Final connected-component and regression audit.

The autonomous workflow must reuse existing Make Data, Training and Inference engines rather than introduce duplicate implementations for Co-Pilot.

### Preservation requirements

- Existing 41-class taxonomy.
- Folder-aware mask and all three spatial-aware masks.
- Existing supervision and loss algorithms.
- Thermal preprocessing defaults.
- Desktop and hosted compatibility.
- Live metrics and CSV downloads.
- Existing GeoJSON export.
- Manual operation alongside automated operation.

**Resume next:** Step 1, Make Data manual line-by-line audit. Verify existing implementations and connected components, implement confirmed improvements, commit and log actual changes, and continue in order. Check regressions, duplication, errors and runtime risks; distinguish actual tests from static inspection. Section 7 remains open. This priority update itself changes documentation only.

## Rules
- Automatically proceed through all applicable audit and roadmap implementations in sequence without waiting for user responses or per-item approval. Commit and log each item, then immediately start the next within the available execution session. If execution must stop, persist the exact checkpoint; resume from it in the next session without repeating work. Do not claim unattended execution when no execution session is active.
- One applicable finding per implementation; commit to GitHub after each.
- Do not run tests or modify the test suite until 50 completed implementations from the F-04 history-selector checkpoint; current count is 12/50.
- Keep this handover and `docs/IMPLEMENTATION_LOG_v2.1.10.70.md` current, avoid redoing commits.
- Do not confuse static verification with executed tests.

## Current checkpoint — 2026-12-14
- Current implementation counter: **12/50** since the F-04 history-selector checkpoint. Tests run: **0**; test-suite modifications: **0**. Do not test or edit tests before 50.
- B-01 through B-15 are recorded as implemented or already present; B-16 has source fixes for JPEG dimensions and estimated peak memory, but tiled JPEG export and BigTIFF embedded-camera-metadata verification remain open.
- F-01, F-03, F-05 and F-06 have source implementations; F-02 now supports resumable image/vector/model and calibration-sidecar uploads plus fresh-session hosted picker authentication. Raw-folder browser upload/grouping remains open. F-04 has Label Inspector rotation/history and Detect & Review ±5° rotation controls.
- H-01 through H-05 have source-level implementation and connected-caller review. Do not mark them runtime-accepted until Windows/POSIX locking, ASGI replay/disconnect, Linux cgroup and Docker/volume/concurrency checks are actually executed.
- Current run committed B-16 memory admission, F-02 calibration sidecars and first-session picker correction, F-04 Detect & Review rotation, F-05 Co-Pilot detection monitoring, and F-06 malformed-polygon guards. M-01/M-02 remain excluded; preserve the canonical 41-class taxonomy and thermal preprocessing defaults.

## Completed
1. B-01: hosted path containment in `thermoai/api.py`. Absolute paths must remain within SOLARPV_DATA_ROOT using existing `resolve_within_root`; reject relative paths in hosted requests; desktop unchanged.

2. B-04: raw internal job result accessor used for all four reviewed ZIP reads; removes 409 rejection and preserves source-root/evidence metadata.

3. B-05: compacted inference results no longer embed a partial manual detection list; count derives from authoritative detections table.

4. B-06: apply raster scale/offset to preview, XYZ tiles and annotation overview; preserve palette indices.

5. B-07: correct pixel-space hard-negative crop coordinates, validate raster bounds, expose selected excluded detection export in review UI.

6. B-08 follow-up: reject non-finite confidence consistently in raw fallback and image evidence export.

7. B-09 follow-up: keep canonical four-corner mapped OBBs within raster bounds; use clipped axis-aligned envelope only when rotated envelope crosses boundary.

8. B-11: pass resolved training device into adapter for fresh and resumed runs; preserve initial hardware and GSD metadata on completion.

9. B-12: omitted training dimensions resolve from configured width×height tile profile; explicit dimensions remain authoritative.

10. B-13: read-only label inspector open; invalid labels reported without deleting files; normalize high-bit-depth grayscale previews.

11. B-14: per-detection batch reclassification undo, raster asset kind correction on registration, cancelling-phase backup guard.

12. B-15: thin-film soiling enabled; annotation known_active_classes consumed; training telemetry callbacks always registered and removed after each invocation. Raster channel-first and untrained inference guards already present.

13. B-16 partial: TIFF storage-tag comparison and raster channel order, provider provenance, eager LightGlue lock, hosted native-dialog restrictions, manifest compatibility. BigTIFF metadata fallback added using Rasterio metadata domains; embedded camera metadata verification unavailable on fallback.

14. PID inference presentation alias: Suspected Crack Module in worker payloads, review UI, store reads/edits and exports. Canonical model name, IDs and taxonomy hash unchanged. Historical exported files unchanged.

## Historical baseline counts
The initial audit checkpoint recorded 12 new implementations and B-01 through B-15 addressed/already fixed. The current implementation counter and open scope are maintained in the Current checkpoint section above.

## Baseline already fixed (do not redo)
- B-02: raster reader handles are closed after the executor exits in `inference.py`. Cancellation's 0.5s join needs separate consideration.
- B-03: cross-track collinearity threshold already implemented in `defect_stitching.py`.

## Additional verified baseline fixes
- B-10: existing worker_progress preserves worker PID, process identity, start time and module metadata during model initialization; no duplicate code change required.

## Next
Continue B/F/H connected-consumer source audit and implement remaining safe partial items. Prioritize B-16 tiled/large-image export limitations and F-02 raw-folder upload/grouping. Keep H-01–H-05 marked acceptance-pending until the required OS/container runtime checks can be executed. Testing remains deferred until 50/50.

### Updated audit PDF checkpoint
Solar PV Codebase Deep Audit Report (1).pdf, audited v2.1.10.69.4, pages 6–7: next findings are F-01 to F-06, not B-17. F-01 authenticated image fetch and download handling implemented; hosted downloads buffer blobs, and runtime validation remains pending. Next F-02 chunked upload UI. Preserve desktop behavior and 640x512 user-selected default. No tests executed in this change.

F-02 partial implementation: hosted root-confined server picker and resumable GeoTIFF upload UI committed. Browser SHA-256 currently limited to 256 MiB to avoid unbounded memory; large-file incremental hashing, raw folders and non-TIFF upload support remain pending. No tests run. Next finish F-02 before F-03.

F-02 follow-up: removed browser 256 MiB cap using incremental SHA-256 in 4 MiB slices; server quotas still apply. No new dependency. Hash correctness and large-file throughput not runtime-tested. Non-TIFF and raw-folder uploads remain pending.

F-02 follow-up: chunked upload supports JPEG/PNG, GeoJSON and ONNX with format-specific completion checks; TIFF-only COG conversion retained. PT uploads deliberately not enabled because untrusted PyTorch checkpoints can execute code when loaded; ONNX validation requires installed onnx package. Folder grouping and calibration sidecars remain pending. No runtime tests executed.

F-03 implemented: native tile viewer 384-entry LRU cache, stale callback identity guards, cache release on modal close. Runtime tests not run. F-02 and B-16 remain partial; next easy item F-06.

F-06 partial: restored missing layers/lock SVG symbols and responsive grid/check CSS. Remaining stale copy and polygon guards require targeted inspection. Retain 640x512 default. No runtime tests run.

F-06 follow-up: corrected dataset and annotation UI defaults/copy to 640x512, guarded empty polygon label and selected overlay rendering. Runtime tests pending; other malformed polygon paths not verified.

S-01 implemented: all seven Windows BAT launchers/installers use %LOCALAPPDATA%\SolarPV_Thermography_AI instead of a personal D: path. Existing saved-folder precedence and ZIP-adjacent fallback unchanged. No runtime tests run. Next S-02.

Launcher consolidation: main BAT automatically checks/installs pinned training stack via install_torch.py, MCP, Fiona, PyCOLMAP and LightGlue if Git is available; optional failures warn and final pip check protects runtime. Existing ONNX provider unchanged; no TensorRT installation. Separate installers retained for recovery. LightGlue upstream pin and safe automatic ONNX provider selection remain pending; Windows runtime validation not run.

Standing requirement: all future changes must preserve hosted Linux/headless operation, authenticated browser workflows, root-confined storage and desktop compatibility. H-04 partial: Docker healthcheck uses configured PORT, default hosted build includes MCP and vector extras, Docker context excludes environment secrets and logs. Linux preflight and container runtime validation remain pending. No tests run.

Simultaneous local/hosted requirement: one backend, shared jobs/database/GPU, authenticated local and remote clients. Hosted startup supports SOLARPV_OPEN_LOCAL_UI=1; loopback host headers accepted while bearer authentication and hosted path confinement remain mandatory. No separate desktop process required. Live hosting toggle and unified desktop/hosted data migration remain pending. No runtime tests run.

Hosted/desktop data continuity: hosted run_api now prioritizes DRONETHERMO_DATA just as desktop startup does, avoiding a second database at SOLARPV_HOME when both variables are set by the Windows launcher. Existing Docker default /data remains unchanged. Existing divergent databases are not automatically merged; live hosting toggle and runtime validation pending.

S-02: Windows directory and source-copy checks now permit documented Cloud Files reparse tags only, reject other reparse tags, and apply consistent checks to saved/preferred/fallback directories. Source marker reuse remains conservative. Windows runtime validation pending; hosted root restrictions unchanged. Next S-03.

S-03 partial: saved Python executable path now UTF-8 without BOM, Program Files discovery includes Python 3.12/3.13, launcher rotates application.log at startup above 10 MiB retaining one backup. CMD Unicode decoding and continuous log rotation remain unverified; ONNX transactional switching and LightGlue pin pending. No tests run.

S-03 follow-up: CUDA and DirectML switchers pre-download target wheel before uninstalling existing providers, then install from staged wheel directory. Download failure preserves existing environment. Post-uninstall installation failure rollback remains pending; no runtime tests.

S-03 follow-up: ONNX switchers stage exact installed provider versions before uninstall, and attempt restoration if replacement installation, pip check or provider verification fails. Rollback is best effort; Windows runtime tests pending.

S-03 follow-up: pin LightGlue upstream commit 5a650c444718caffc2669dc0094cde908f42dd73 (verified upstream main SHA at selection), align localization PyTorch requirement with training 2.9.1 and use existing hardware-aware installer for missing/incompatible torch in recovery script. Hosted localization extra shares the same torch pin. Compatibility not runtime-tested. Shared bootstrap remains pending.

H-01 partial: upload chunk spools now use root/.spool on persistent upload storage instead of system /tmp; validate directory and free space; batch writes at 1 MiB to reduce threadpool hops. Existing chunk hash/size checks and session locks preserved. Atomic promotion, lock eviction and retention policy remain pending. No runtime tests.

H-01 follow-up: in-memory upload locks now reference-count holders and waiters and evict only after the final reference exits, preserving cross-process file locking. On-disk lock files deliberately retained to avoid inode races. Atomic spool promotion and source retention remain pending. No runtime tests.

H-01 follow-up: named spool file is flushed/fsynced and closed before atomic promotion into chunk target (Windows-compatible close-before-rename); duplicate and failure paths remove spool file. No second chunk copy. Crash-orphan spool cleanup and cross-device mount handling remain pending; raw TIFF retained. No runtime tests.

H-01 follow-up: new spool names include creator PID; startup cleanup removes expired regular spool files on POSIX only when creator PID no longer exists. Windows and legacy anonymous spool files retained conservatively. Original TIFFs retained intentionally; automatic deletion not authorized. No runtime tests. Next H-02.

H-02: automatic CUDA/DirectML/CPU selection already exists in ONNX detector; added Linux affinity and common cgroup v1/v2 quota-aware default intra-op thread count. Explicit thread settings and Windows defaults unchanged. Nested nonstandard cgroup mount layouts and runtime benchmarks remain unverified. No tests run.

H-03 partial: all synchronous SQLite reads in async SSE route offloaded to Starlette worker pool; synchronous status/event routes unchanged. JSON body cap pending. No runtime tests.

H-03 follow-up: hosted JSON POST/PUT/PATCH path validation now caps declared and actual streamed bodies at 16 MiB, returning 413 before unbounded buffering; malformed lengths return 400. Binary chunk uploads and desktop behavior unchanged. Starlette replay compatibility and large legitimate JSON requests require runtime validation. No tests run.

H-04 follow-up: deployment preflight no longer requires Windows BAT/PS1 files or duplicate launcher checks on Linux; uses DRONETHERMO_DATA precedence consistent with hosted startup; report publication uses unique temporary files. Windows checks retained. Docker build/runtime validation pending. No tests run. Next H-05.

H-05 partial: standalone raw-image anomaly copies and manifest now live in a unique run directory beneath the existing sibling anomaly folder; no previous-run deletion. Existing per-image output paths preserved in results. Retention of these user-adjacent copies intentionally conservative; managed temporary artifact TTL review pending. No runtime tests.

H-05 retention follow-up: existing TTL sweep already covers managed datasets, reviewed ZIPs, evidence and Co-Pilot inputs. Hardened direct-child and evidence directory checks against linked path components, removed duplicate evidence root check. User-adjacent anomaly copies are not automatically deleted. Runtime validation pending; next M-01.

M-01 partial: introduced explicit model-specific taxonomy loader with variable positive class count, unique stable IDs/names and contiguous model indices; canonical 41-class loader and training validation unchanged. No runtime callers switched yet; model/run persistence, database migration, decoder/UI/export integration remain pending. No tests run.

M-01 partial: model registry accepts explicit taxonomy_path, validates profile/hash and stores ordered taxonomy snapshot in existing metadata_json; reserved snapshot cannot be injected through generic metadata. Existing callers unchanged. No schema migration yet; noncanonical inference remains disabled pending decoder, detection storage and UI integration. No tests run.

M-01 user-directed taxonomy change: v2 reserves index 33 for class ID 112 combiner_box_offline; other 40 indices unchanged. Archived exact v1 taxonomy in config/classes_v1.json. Make Data excludes legacy 318 clip_boundary from trainable features. IMPORTANT: legacy checkpoint compatibility, profile defaults in store and other consumers, dataset preparation marker geometry handling, fine-tune migration and inference gates still require integration; do not deploy v2 with old weights until verified. No tests run.

M-01 compatibility partial: registry defaults to thermal v2; exact archived v1 checksum selects v1 profile for legacy registrations. Existing rows unchanged. Legacy checkpoints without taxonomy checksum, dataset migration and inference dispatch remain pending. No tests run.

M-01 legacy dataset compatibility: exact v1 ordered names accepted in virtual training preparation if no index-33 rows exist. Legacy index-33 supervision removed; in-memory names upgraded to v2, original YAML/labels unchanged. Legacy datasets containing index-33 labels fail explicitly rather than silently relabel. Other training/API validation paths and checkpoint migration remain pending. No tests run.

M-01 checkpoint compatibility: training job runner accepts exact archived v1 checkpoint names for fine-tuning against exact current v2 dataset names. Rejects cross-taxonomy optimizer resume and all other mismatches. User confirmed index 33 was unused placeholder, not an actual defect. Adapter-level validation and inference gates still need inspection; runtime untested.

M-01 adapter compatibility: explicit allow_legacy_finetune keyword permits exact v1 checkpoint mapping only against canonical v2; training runner enables it only for FineTune, never ResumeFromLast or inference. Existing strict default retained. No tests run; next inspect inference/export and API validation.

M-01 ONNX safety: sidecar presence alone no longer authorizes inference without embedded names; requires validated sidecar class map or matching taxonomy checksum. Prevents unknown legacy index 33 from being interpreted as CB Offline. Legacy inference dispatch remains pending. No tests run.

M-01 legacy PT inference partial: exact v1 checkpoint names accepted against canonical v2 only; suppress unused index 33 in predict_batch; other indices unchanged. Direct adapter training rejects legacy optimizer resume. Existing runner fine-tune check retained. Export and model registry callers must still preserve actual checkpoint taxonomy; ONNX compatibility pending. No tests run.

M-01 ONNX legacy inference: recognize exact archived names/hash, reject conflicting embedded/sidecar taxonomy, suppress legacy index 33 before returning detections. Current models unchanged. Export metadata and registry lineage remain pending. No tests run.

M-01 export adapter: release metadata checksum/count follows actual checkpoint names, including exact archived v1, rather than active canonical v2. Caller-side sidecar class map and registry profile still need verification. No tests run.

M-01 export API: sidecar class entries and registry profile/hash now use release checksum-selected taxonomy (v1 or v2), not unconditional current mapping. Unknown checksum rejected. No tests run. Remaining: inference registration lineage, packaging archived config, other consumers and general dynamic taxonomy.

M-01 inference registration: API no longer asserts current taxonomy before model validation; new artifacts register unverified, existing exact artifact registrations retain their profile/hash. Worker promotion to verified taxonomy still pending, including transition of unverified rows to verified on export. No tests run.

M-01 registry promotion: allow existing unverified artifact with no class hash to acquire explicit verified profile/hash on subsequent registration; preserve conflict checks for established profiles. Worker invocation still pending. No tests run.

M-01 worker integration: after adapter load/cache retrieval, register verified v1/v2 taxonomy and link run to verified artifact before detections. Existing profile/hash conflicts fail safely. Additional model checksum read per job; packaging and stale historical registry conflicts still need attention. No tests run.

M-01 deployment preflight: require archived config/classes_v1.json and verify 41-class maps differ only at index 33 (318 to 112). Docker source-copy already includes both files. Standalone wheel config packaging remains a separate limitation. No tests run.

M-01 canonical safeguard: v2 loader checks archived v1 profile and exact equality of all 40 unaffected entries, plus approved ID/name at index 33. Explicit model-specific loader remains independent. Archive must accompany canonical v2 config; cached v2 map refresh follows current file stat, not archive stat. No tests run.

M-02 partial: shared raster display profile honors explicit unique GDAL red/green/blue roles, then exact band descriptions, instead of unconditional first-three order. Existing single-band/palette and unlabelled legacy behavior retained. Wavelength metadata, explicit modality, fixed physical scaling and per-band normalization pending. No tests run.

M-03: replace perimeter window sampling with bounded 1024x1024 decimated full-footprint sampling, retaining scale/offset, band masks and dataset mask. Existing range estimator retained. Actual I/O speed depends on source overviews; no benchmarks or tests run. M-02 normalization remains pending.

M-02 partial: explicitly tagged reflectance bands (GDAL units reflectance/unitless reflectance) use fixed physical [0,1] display range after existing scale/offset conversion, avoiding scene-dependent stretching. Explicit ranges now honored even for uint8. No guessed calibration for untagged rasters. Wavelength metadata, per-band profiles and model-specific preprocessing still pending; no tests run.

M-02 wavelength fallback: when explicit RGB roles and descriptions are absent, recognize unique visible-band centre wavelengths with explicit nm or micrometre units from per-band tags. Ambiguous or unlabelled data retains legacy order; no inferred calibration. Per-band normalization and model modality contract remain pending. No tests run.

M-02 opt-in per-band normalization: high-bit-depth three-band rasters tagged SOLARPV_NORMALIZATION=per_band use independent asset-wide ranges; shared thermal stretch and fixed reflectance range remain defaults. Invalid bands render black. UI/model preprocessing contract and external callers of display profile still need verification. No tests run.

M-04 partial: wire existing InferenceConfig.class_agnostic_nms into orthomosaic deduplication. Default remains class-aware; opt-in cross-class suppression uses IoU only and never merges cross-class evidence. Raw-frame consensus unchanged. API/UI exposure and remaining M-04 channel/grayscale work pending. No tests run.

M-04 grayscale duplication: single and folder Make Dataset requests now default create_grayscale_mirror=false; explicit API opt-in preserves prior mirror generation. Existing datasets untouched. UI opt-in and disk budgeting for explicitly requested mirrors pending. No tests run.

M-04 ONNX safety: RGB letterbox accepts actual HWC single-channel grayscale, rejects empty images and extra channels rather than silently discarding spectral data. Existing RGB model contract unchanged. Direct RGBA callers must explicitly convert to RGB. Full multispectral tensor preprocessing and modality-aware model support pending; no tests run.

M-05 partial: added transactional SQLite claim_queued_worker_job for independent worker ownership, preserving the shared accelerator slot and skipping cancelling jobs. Not wired into dispatch yet; existing desktop and hosted behavior unchanged. Lease renewal, fenced completion, restart recovery and independent worker integration remain pending. No tests run or edited.

M-05 follow-up: added ownership-checked heartbeat_worker_claim with transactional progress merge and no phase/status changes. Heartbeats are diagnostic only; automatic expiry/reassignment deliberately disabled until fenced writes and recovery are implemented. No runtime caller switched, no tests run or edited. Next preserve claim fields in update_job and integrate fenced execution/recovery.

M-05 follow-up: update_job preserves authoritative dispatch ownership, claim timestamp and heartbeat across progress replacements for claimed jobs. Legacy unclaimed jobs unchanged. Fenced execution and recovery remain pending; no tests run or edited.

M-05 follow-up: update_job accepts optional dispatch_owner and verifies active ownership within the same write transaction before any status/progress/result mutation. Legacy administrative callers unchanged; independent worker callers and detection-table writes are not yet fenced, so automatic reassignment remains disabled. No tests run or edited.

M-05 follow-up: inference detection snapshot persistence now supports transactional dispatch-owner fencing before asset/detection writes. Legacy callers unchanged; independent worker integration and recovery still pending. No tests run or edited.

M-05 follow-up: added interrupt_worker_claim for supervisor-confirmed worker termination, with atomic owner verification, terminal job/run transitions and lifecycle event. No automatic timeout-based retry or reassignment; supervisor integration remains pending. No tests run or edited.

M-05 follow-up: API restart recovery no longer interrupts independently claimed jobs based on local PID visibility. Independent supervisors must confirm termination and retire claims; abandoned claims remain reserved until that integration exists. Legacy child-process recovery unchanged. No tests run or edited.

M-05 follow-up: exclude independently claimed jobs from the legacy API PID reaper's active-worker listing, preventing cross-container PID checks or cancellation termination from affecting external workers. Independent supervisor still pending; no tests run or edited.

Section 7.1: removed redundant second evidence-root validation in retention sweep; retained first guard, linked-component checks and missing-root behavior. Desktop and hosted paths unchanged. No tests run or edited. M-05 remains paused at .8 per user priority.


M-05.9.1 partial: legacy inference service and stdin worker reject independently claimed jobs; exception handler avoids updating claimed jobs. Commits 9df92deb5eee47ee4fc6d6bdae1494ab0854a29f and ecb85bb87588b55c2c2206b219f88c9d2b27c1bf. These checks are not transactional fencing; independent dispatch remains disabled. Next propagate explicit owner through service, runner and worker writes. No tests run or edited; scheduled test run remains overdue.


M-05.9.2 partial: InferenceExecutionService now accepts an explicit dispatch_owner, verifies it against the persisted claim, and passes it into InferenceJobRunner. Runner verifies the owner before entering execution, fences job progress/status writes through SQLiteStore.update_job(dispatch_owner=...), and fences final detection persistence through persist_inference_result(dispatch_owner=...). Persistent inference worker supports an owner token for single-job and newline-delimited serve commands; legacy unowned commands remain compatible and cannot run claimed jobs. Commits: 23c2f224b43e338d6fbc63cd1d33bda69cc982d3, 6d16f02583c1af04ba3f4339ccb06fd14090b8a0, 872f9ecf73f0b9fad9afe142ac3970b052735384, 257f2a5b76206bbaddf89ec6eb4626f3e3057942. Not yet wired to an independent supervisor/claim loop; lease heartbeat, fenced worker terminal handling and restart recovery remain. No tests run or edited.


M-05.9.3 partial: added SQLiteStore.claim_worker_job(job_id, owner) to atomically claim the specific inference request without consuming an older queued job; it preserves the global inference/training accelerator reservation and records claim event/progress. PersistentWorkerChannel.dispatch now transmits the owner token. API inference submission creates an owner token, claims the exact job before dispatch, sends it to the worker, heartbeats the claim every 3 seconds, and fences supervisor failure/exit writes with dispatch_owner. If heartbeat ownership is lost, supervisor stops writing rather than touching another owner's job. Commits: 475d8ebd5773a20767822c5087d3724b1b4d3552, 40e477b6d8957173dc1546cda23872db01a512d2, 31d709a7af856c6b6d6c31d004396d3e6df46bc9. Still pending: runtime validation of startup/claim/heartbeat and failure paths; explicit cancellation confirmation integration and safe restart recovery; no tests run or edited.


M-05.9.3 follow-up: API claim conflict now returns HTTP 409 without attempting a fenced write under an owner that was never acquired. The supervisor's unexpected-exception failure transition now also supplies dispatch_owner, closing an unfenced terminal-write path. Commit: 6d13416e5285bd0e2b505d23437bc72426165d3b. No tests run or edited.


M-05.9 restart recovery/cancellation follow-up: retained-worker reaper now retires an inference dispatch claim only after the persisted worker PID identity no longer matches, using interrupt_worker_claim(job_id, owner); heartbeat age alone never triggers reassignment. Cancellation grace enforcement now covers inference as well as training and writes terminal cancellation with dispatch_owner fencing only after process-tree termination reports verified+terminated. Commits: 4d2a59fecb7cd571c875c8bfb745de59fda032e2, 6c9d6df7fbf1f067242c8c9bf750a6aaf7830920. No tests run or edited.


M-05.9 restart-recovery correction: list_active_worker_jobs previously filtered out every job with dispatch_owner, which meant the API restart reaper could never observe independently claimed inference workers despite the reaper's owner-aware retirement branch. It now includes claimed workers and exposes dispatch_owner in the lightweight record; the reaper can therefore retain a matching live process or call interrupt_worker_claim only after process identity loss. Commit: 9b5401c41901d2998ede56ce0215d3f63b958b2e. No tests run or edited.


M-05.9 correction: fixed a malformed literal backslash-n sequence in the owner-aware _job_update callback in inference_job_runner.py; it is now a valid multiline Python lambda expression. Also exposed claimed inference jobs in list_active_worker_jobs so the API restart reaper can observe and retire them after process identity loss. Commits: 9b5401c41901d2998ede56ce0215d3f63b958b2e and d0b275b01092ac91d32a218b4afa1765fd7c691e. Tests remain unexecuted and unmodified.


M-05.9 follow-up: worker-process attachment is now transactionally owner-fenced. SQLiteStore.attach_worker_process rejects a mismatched/missing owner for claimed jobs, rejects an owner when the claim has changed, and requires claimed jobs to remain running before attaching PID/process identity metadata. The inference API passes its exact dispatch_owner into attachment. Commits: 15f1d7694ec3e66aaad3a54257227a0dfd1ab461 and c8b077446a8ab63332a3528252ee5ba3f42af126. No tests run or edited.


M-05.9 dispatch-start failure correction: PersistentWorkerChannel wraps child startup/pipe failures in WorkerDispatchError (a WorkerDispatchError is not an OSError), but the API only caught OSError/BrokenPipeError. It now catches WorkerDispatchError too and records the owner-fenced worker_start_failed terminal state instead of leaving a running claim with no attached PID for the restart reaper to recover. Commit: decb38849d771313c9b7f1145d268933e865e174. No tests run or edited.


M-05.9 fast-worker race correction: owner-fenced attach_worker_process no longer rejects a matching claim solely because the worker already reached a terminal state before the API parent persisted its PID metadata. It still rejects missing/mismatched owners and only merges process metadata, never changing a terminal status back to running. This preserves the documented fast-worker race behavior while retaining ownership fencing. Commit: 05aa28c45b95c3da0b4092f171280de1b7aea30f. No tests run or edited.


M-05.9 API response consistency: inference submission now reads the durable job record after worker attachment/supervisor startup and returns the actual status and phase, rather than always reporting 'queued' after the job has already been atomically claimed as running (or potentially completed by a fast worker). Commit: d8fee49b134676baecd99260249d2b6376c60d1. No tests run or edited.


M-05.9 restart crash-window closure: PersistentWorkerChannel.dispatch accepts a before_send callback and fails closed if PID/identity persistence fails; API inference submission now transactionally attaches a verified PID + process identity before writing the executable job command to the warm worker. The API restart reaper can now safely interrupt an inference claim with no persisted PID, because the command is not sent until after attachment; it still requires exact process identity loss before retiring claims with a PID. This closes the previously unsafe claim→spawn→send→attach window without age-based recovery. Commits: 308b703e71fa5b150fdbd8c64637407a8f701f13, c84a82b1942af42a67ef94a8b951ad7736e3929b, abfb68e10d491eb4f8fb95f1939f0d692d789a61, 7b664650df950572f179a811803401622e01787. No tests run or edited.


Connected-component geometry audit (M-05 continuation): reviewed thermoai/defect_stitching.py union-find grouping. Pairwise _can_stitch() checks alone allowed transitive A-B and B-C matches to accumulate lateral drift across a component, potentially bridging neighbouring PV rows even though no individual edge exceeded the 0.35×short-side gate. Union now validates the entire proposed component against a stable reference major axis: every member must remain within the class angle tolerance and the 0.35×minimum-short-side cross-track corridor; source-tile uniqueness remains enforced. This preserves long along-axis multi-tile defects while rejecting sideways chain drift. Commit: c8d697c4775807329432c8b4a021755ab000f830. No tests run or edited.


Updated PDF audit continuation (Phase 1 / F-03): verified the native XYZ viewer already uses a bounded 384-entry LRU tile cache (within the audit's 300–512 target), but closing the dialog did not release decoded image objects or cancel in-flight tile loads. Added ntClearTileCache() to detach load/error callbacks, clear image src references, null image handles, and clear the Map; invoke it before replacing viewer content, on load failure, and when closing the viewer; close also clears NT.info and pointer state. This closes the viewer-lifecycle leak without changing tile rendering or cache capacity. Commit: fd853a1a0480a7434a21f54cb40df376a1be53e6. No tests run or edited.


F-01 hosted image authentication follow-up: source inspection confirmed all five protected image call sites (annotation overview, annotation tiles, Detect & Review preview, native XYZ tiles, and Label Inspector images) route through loadProtectedImage(), but that helper bypassed fetchWithHostedAuth() whenever no token was already cached and assigned the protected API URL directly to img.src. A fresh hosted browser session therefore received HTTP 401 without opening the token prompt. The helper now always uses fetchWithHostedAuth(), which prompts and retries on the first 401; it then loads a Blob URL and revokes it on image load/error. Desktop mode remains compatible because the same fetch path works without bearer auth there. Connected call sites were checked; no separate unauthenticated image loader remains among these five paths. Commit: c417d4794dbf3eb630b4d28b314dc154c789dd49. No tests run or edited.


Release v2.1.10.70: version rollover; original audit baseline remains unchanged.


v2.1.10.70 — F-02 source reconciliation: hosted browser already hashes files incrementally, persists session ID, pages received chunk status and uploads missing chunks. No duplicate implementation. F-05: removed unconditional browser-side VLM followup and its unused candidate sampler. First response and pending actions remain visible; operator can explicitly request further comparison in the same conversation. This intentionally removes automatic second-pass sampling; server-side tool orchestration is unchanged. Commit 08bdafbc06f96e7da7331758a4c424fad7e5ae87. No tests run or edited.


v2.1.10.70 — H-01 reconciliation: current chunk receiver already spools to the upload volume and atomically renames into staging, avoiding a second chunk copy. F-02 adjacent fix: closing hosted picker now aborts active chunk fetch and prevents subsequent chunks/completion from starting; staged chunks remain resumable. Hashing or completion already underway may finish. Commit 7ecaeafc04b8c3a5b61a443d2ec51906d4fdb77a. No tests run or edited.


v2.1.10.70 — F-03 follow-up: native tile entries now own AbortControllers; LRU eviction and viewer cleanup abort pending authenticated fetches and revoke pending Blob URLs, while normal image loads remain unchanged. Server work already started may finish. Commit 64a6d33f803a02a47ed442f064714d89c5f22811. Existing GitHub CI runs independently; no test files modified.


F-03 closure follow-up: native dialog close event (including Escape) now invokes ntClearTileCache instead of directly clearing the Map, ensuring pending fetch cancellation and Blob cleanup on implicit closure. Commit d4502d22121906be0a2d981132f8e7a23db4ec46. CI validation pending; no test files modified.


F-01 download follow-up: remove direct unauthenticated anchor fallback from downloadProtected so fresh hosted sessions prompt/retry via fetchWithHostedAuth. Desktop downloads now also buffer the response as a Blob, which increases memory use for large ZIPs; streaming download design remains pending. Commit d549ff0db3963a0d96514df354bc01622d35a56c. CI validation pending; no test files modified.


F-01/F-02/F-03 adjacent verification: authenticated fetch previously converted AbortError to server connectivity failure and could retry after cancellation during token entry. Preserve cancellation errors and check signal before authentication retry. Shared token prompt itself is not cancelled. Commit 08a981df8dec1b0279849ebbb796b7808413bb67. CI pending; no test files modified.


F-02 follow-up: verified chunk cancellation already exists but incremental SHA-256 hashing continued after picker closure. Pass existing AbortSignal into hashing and check before/after each 4 MiB read and before padding; suppress detached dialog error updates. Current read/block may finish; server finalization unchanged. Commit fcb8dede83b3dc677162b627a9d6329835598b2a. CI pending; no test files modified.


F-02 connected-component review: inspected browser resume flow and chunked_uploads.py status/manifest/finalization contract. Resume key previously used only content digest, permitting identical content with different filenames to reuse the wrong destination. Key now includes filename, validates status filename/size, checks cancellation before session creation and tolerates blocked localStorage writes. Old digest-only resume keys are not migrated; abandoned staging follows existing retention. Commit 48de3cbe7cf7a0a7e753276f3f141dd62c3f9640. CI pending; no test files modified.


F-04 partial: Label Inspector frontend now validates dataset-specific nonnegative integer class indices and matching display-name coverage rather than requiring exactly 41 classes. Existing canonical datasets remain supported; training/inference taxonomy restrictions unchanged. OBB rotation and historical run reopening remain separate. Commit: fa5df188660a885e6d2ed46b1c0fe3ffb5132ed3. Runtime tests pending.


F-04 OBB rotation: added undoable ±5 degree toolbar controls in Label Inspector, rotating about centroid in pixel coordinates and rejecting out-of-bounds results without clipping. Existing label serialization and save API reused. Commit e0da4ce3b451c5f0640363662473d64d050b3774. Runtime tests not executed; historical run reopening remains pending. Scheduled test run overdue.


F-04 historical reopening: added Open previous run by completed inference job ID, using shared result bootstrap and existing authenticated paginated review endpoints. Pending edits block reopening. Commit 189a36c3f13bbaef5ddedaa6a547e50ce95968b8. Job ID entry is manual; history selector and runtime validation remain pending. No tests executed; scheduled tests overdue.


F-04 history selector: completed default-project inference jobs can be selected and refreshed, replacing manual ID entry (eb45b5870a70e4adff480b5cc19c9733c70c9da5). User revised testing schedule: defer tests and test-suite updates until 50 completed implementations from the history-selector checkpoint; count 1/50. Runtime validation pending.


F-01: authenticated ZIP downloads stream response.body directly into a user-selected file via File System Access API where supported; unsupported/permission-restricted browsers retain authenticated Blob fallback. Picker cancellation stops before network request; writable creation failure cancels response body. Commit b0b3d0f9d110143b3fb37bb8f9c9b885d30e41b5. Testing deferred, count 2/50. Runtime validation pending.


M-04 (3/50): expose opt-in class-agnostic orthomosaic deduplication through DetectRequest, worker configuration and Detect & Review checkbox. Default remains class-aware; raw-frame consensus and AI action defaults unchanged. No tests run or edited.


M-04 (4/50): Make Dataset UI now exposes optional grayscale mirror for single and folder builds; only show grayscale training shortcut when mirror exists. Default off; disk budgeting remains pending. No tests run or edited.


M-04 (5/50): grayscale mirror checks destination volume capacity before staging, estimates re-encoded image size from dimensions, includes overhead and 64 MiB reserve, rechecks free space per file. Existing unchanged mirrors skip budgeting; staging cleanup retained. Estimate conservative, not a disk reservation; existing dataset builder rolls back newly created original if requested mirror fails. No tests run or edited.


B-16 (6/50): annotated JPEG renderer now rejects dimensions above libjpeg's 65,500-pixel per-axis limit before full raster read and embedded metadata extraction. No resizing or coordinate changes; oversized source export fails explicitly. Large pixel-count memory budgeting and tiled JPEG export remain separate. No tests run or edited.


Regression reconciliation (user authorized test updates): addressed all 17 reported Ubuntu Python 3.12 failures by source inspection and committed corrections. Taxonomy test ordering 4035bc5/cad4094; grayscale opt-in 8e434e8; config fixtures ef0e1f9; worker ownership fixtures 417ed0d; persisted pixel crop fixture 6a74ced; transactional installer assertions c72f4c8; single-pass VLM assertions 186c2ba. Actual release marker mismatch fixed in dataset_builder.py 6874b43 and seven Windows launchers/installers ccb5c9d, d3cf95d, 62468af, b498b73, 5da630b, 03befd2, 5d30a0e. No independent runtime execution performed; passing status not established. Full source audit, dedicated YOLO runtime and dependency vulnerability remediation remain pending. M-02 deferred; taxonomy unchanged. User requested independent source audit rather than reliance on CI.


H-01 follow-up: cross-filesystem upload storage rejected at router startup (4163311). Windows orphan cleanup already exists in current source; do not duplicate. Runtime validation pending. Original uploads retained. Next H-02 cgroup inspection.


**User decision (2026-12-14): M-01 is not required.** Skip remaining M-01 work; retain existing implementations and the canonical 41-class taxonomy unchanged. Continue H-series fixes.


**User decision (2026-12-14): M-02 is not required.** Skip all remaining M-02 preprocessing/modality enhancements; retain existing implementations and thermal preprocessing defaults. M-01 also remains not required. Continue applicable H-series work.


H-series follow-up: H-01 same-filesystem startup guard (4163311), existing Windows orphan cleanup verified; H-02 nested CPU quotas (c89bbae) and custom mount discovery (ffeb3f5); H-03 cached JSON replay/disconnect handling (0599fb7); H-04 root-owned container source (a812c0e). Runtime tests and Docker build remain unverified. Next H-05 retention inspection. M-01/M-02 not required per user.


H-05 follow-up: reject linked ancestors for dataset, Co-Pilot, evidence and reviewed ZIP retention roots (35d0157). No original imagery deletion authorized. H-01–H-05 source follow-ups committed; runtime validation remains pending. M-01 and M-02 excluded by user.


### Manual PDF re-audit follow-up
B-02 reader cleanup verified after executor shutdown; bounded producer join still needs lifecycle review. B-03 cross-track and component guards present. B-04 four raw-result accessor calls present; B-05 authoritative detection rehydration present, export trace pending. H-03 malformed JSON handling f7304d4 and regression tests 5649dfc; B-01/H-03 headerless JSON guard 427149c and regression c5faa95 preserve explicit raw streaming routes. Runtime results pending. Relative path consumers still require inspection. M-01/M-02 enhancements remain excluded by user direction.


Section 7 cleanup: removed unused ONNXRuntimeOBBAdapter.close output-name cache assignment; actual detector-owned cache initialization, reads and cleanup remain intact. Commit 011aeeba19395287d147a9d23dd4e283b0f76769. Static inspection only; tests not executed. Remaining Section 7 items pending reconciliation.


Section 7.2: legacy create_app(worker_mode=True) now delegates directly to create_inference_runtime; removed mock HTTP classes and redundant conditional API/router construction. Existing worker runtime and desktop/hosted API paths retained. Commit d88d02f7efe9738ec0d8e8fc80719839d0c0235d. Fake host decorators remain pending caller verification; runtime tests not executed.


Section 7.2 follow-up: removed fake HTTP decorators and include_router from HeadlessWorkerHost (7d754cb); updated connected worker runtime regression test (49244ec) to assert state/version and absence of HTTP methods. Inspected inference and training worker entry points; runtime tests and exhaustive repository caller scan remain unverified. Next: Section 7.3 API modularization.


Section 7.3.1: extracted backup/restore/support endpoints into routes/maintenance.py (e0f8381, fe55b97). Manually verified route URLs, request annotation, lock identity, streaming limits, error handling and cleanup. Existing backup integration tests use unchanged HTTP endpoints; no test changes required for those inspected. Runtime execution and broader caller inspection pending. Next: further independent API router extraction.


Section 7.3.2: extracted ONNX provider, AI integration and MCP status endpoints into routes/system_integrations.py (df3a96b, 8548958). Adjusted package-root depth for installer discovery; retained desktop restrictions and request typing. Inspected MCP, ONNX provider, AI provider security and API workflow tests; no affected patch targets found in those files. Runtime tests and exhaustive caller inspection pending. Next: additional API extraction.


Section 7.3.3: extracted five negative-sample management endpoints (cc6d75c, 043c23d). Verified shared store factory remains available to four training/dataset consumers; inspected hard-negative mining, normalization and API workflow tests, with no affected references found. Runtime tests and exhaustive caller inspection pending. Next: further API modularization.


### Mandatory implementation workflow
For every remaining audit implementation, inspect connected backend/frontend consumers, imports, shared state, security boundaries and affected tests before and after editing. Resolve discovered regressions and update affected components in the same implementation cycle; do not defer known issues. Preserve desktop/hosted compatibility and existing taxonomy. Record actual validation results and any unresolved limitations; never equate source inspection with passing runtime tests.


Section 7.3.4: extracted canonical class metadata and defect guidance endpoints into routes/detection_metadata.py (c6a5be5, a859118). Preserved query constraints, class map, response fields and errors; no taxonomy changes. Inspected related defect reference/taxonomy tests and API workflow/UI entry files. Runtime tests and exhaustive frontend caller inspection pending.


Section 7.3.5: extracted dataset make/make-folder endpoints into routes/dataset_build.py (1dbe218, 59afd6b); preserved all builder arguments, technology folder and optional grayscale mirror behavior. Removed unused exception imports. Inspected batch dataset, grayscale and API workflow tests. Runtime and exhaustive frontend verification pending.


Section 7.3.6: extracted ONNX export endpoint into routes/onnx_export.py (6435e43, 9facf72). Injected existing app state, store, settings, app home and training snapshot; preserved shared locks, model registry, taxonomy and rollback behavior. Inspected ONNX provider and API workflow test references. Runtime tests and exhaustive consumer verification pending.


Section 7.3.7: extracted live training metrics, training-run listing and historical run metrics endpoints into routes/training_metrics.py (a011952, d384511). Injected existing settings, training snapshot and configured-runs resolver; retained path containment checks and existing response/error contracts. Inspected training live-metrics, installation persistence, API modularization and request-injection tests. Runtime tests and exhaustive frontend caller verification pending.


Section 7.3.8: extracted image preview and native-pixel raster tile endpoints into routes/raster_preview.py (57795a8, 111cbd8). Preserved run-linked asset checks, symlink rejection, raster cache ownership, palette nearest-neighbor resampling, tile bounds, response headers and existing route URLs. Inspected API workflow native-tile tests and palette/display parity tests; runtime tests and exhaustive frontend caller verification pending.


Section 7.3.9: extracted detection review, exclude, undo, geometry/class editing, run lineage and manually reviewed missed-issue dataset endpoints into routes/detection_actions.py (782b8d1, 88a3ef0). Connected-component inspection found an existing routes/detection_review.py module with a different build_router signature; avoided collision by using a distinct actions module and corrected API registration before proceeding. Existing review endpoint workflow tests remain on unchanged URLs. Runtime tests and exhaustive frontend caller checks pending.


Section 7.3.9 duplicate/regression audit follow-up: confirmed detection_actions.py owns mutation endpoints while the pre-existing detection_review.py owns GET listing/summary/page endpoints; no overlapping path+HTTP-method registrations were found in these two modules. Removed the now-unused list_review_dataset_yamls import and orphaned api.py _borrow_raster helper (4469851). Found and fixed a real extraction regression: AI Co-Pilot add_detection still called the removed endpoint-local add_reviewed_missed_issue function. Shared its implementation as save_reviewed_missed_issue in detection_actions.py (a846a7f) and updated the Co-Pilot caller (3455d79). API no longer defines the extracted action endpoints. Test files were inspected but left unchanged; runtime tests were not run. Further full-app route collision and desktop/hosted integration validation remain pending.


Section 7.3.10: extracted Co-Pilot attachment upload and delete endpoints into routes/copilot_support.py (85e147c, 04b5fe1). Injected app_home, shared attachment-sweep callback and store; retained extension allowlist, 512 MiB streaming cap, empty-file rejection, symlink/path-boundary checks, cleanup on failure, retention sweep and existing URL contracts. Verified the old upload/delete handlers were removed from api.py and route paths are unique within the extracted module. Conversation retrieval remains in api.py (not part of this extraction). Frontend code search returned no indexed matches, so frontend callers were not exhaustively verified. Tests were not modified or run per standing instruction. Desktop/hosted integration runtime validation remains pending.


### Cross-audit regression sweep after Section 7.3.10
Manually revisited prior extracted routers and the connected API wiring rather than proceeding directly to another extraction. Found and fixed a runtime NameError in routes/raster_preview.py: Path was used by preview/tile handlers but not imported (47a42b0). Found an unnecessary injected SQLite store parameter in routes/copilot_support.py; removed it and its API registration argument (9e1fa97, ed9c4fa), since the attachment routes use app_home and the sweep callback only. Rechecked the extracted route definitions, builder signatures, imports and shared dependencies for dataset_build, detection_metadata, negative_samples, onnx_export, training_metrics, raster_preview, detection_actions, detection_review, system_integrations and copilot_support. No runtime tests were run and the full application route table was not instantiated; duplicate-path checks remain source-level only. Frontend search is not authoritative because GitHub code search returned no indexed matches. Next: complete cross-router route-collision audit and continue Section 7 only where extraction/removal materially reduces complexity.


### Section 7.3.11 — Cross-extraction cleanup and regression review
Reviewed the prior extracted route modules and API registrations, focusing on import ownership, builder signatures, shared state and duplicate work. Confirmed raster_preview._borrow_raster is intentionally used to borrow the thread-local cached GDAL handle without closing it; it is not dead code. Removed the redundant inner BytesIO import in raster_preview.py (5a2af6b). Corrected stale copilot_support.py module and builder docstrings after confirming that this module owns attachment upload/deletion only, not conversation retrieval (e6737bf). The previous raster Path import regression (47a42b0), Co-Pilot store injection cleanup (9e1fa97, ed9c4fa), and AI add_detection shared-helper correction (a846a7f, 3455d79) remain present in the inspected source. No new route extraction was justified by this pass. Static source review only: a live FastAPI application route-table collision audit, runtime tests, desktop/hosted startup checks and complete frontend caller verification have not been performed. Existing tests were not edited or run.


### H-series cross-audit continuation (2026-12-14)
Manually rechecked H-01 through H-05 implementation paths and connected modules. H-01: confirmed persistent-volume .spool, fsync + atomic os.replace into staging, same-filesystem startup guard, per-session cross-process lock, creator-PID orphan cleanup and TTL cleanup. Removed unused _publish_spooled_chunk helper; live path uses os.replace directly (commit ff292b7). H-02: rechecked Linux affinity and cgroup v1/v2 quota traversal plus mountinfo discovery; explicit thread settings remain authoritative. H-03: rechecked bounded JSON request streaming, declared/actual 16 MiB caps, headerless raw-body exceptions and Starlette receive replay comments; runtime behavior remains unverified. H-04: rechecked Linux preflight file filtering, DRONETHERMO_DATA precedence, root-owned Docker source, non-root runtime and /data volume; Docker build/startup not run. H-05: found that cleanup_managed_artifacts resolved app_home before checking whether the supplied root itself was a symlink/reparse point. Added a real-directory/non-linked-root guard before resolving or reading store references (commit f62e612); inspected tests/test_managed_retention.py call patterns for compatibility. No tests were run or modified. H-01/H-05 source corrections are committed; H-02/H-03/H-04 source review completed but platform/runtime acceptance remains pending. Do not mark H-01–H-05 fully verified until tests, Windows checks and Linux/Docker checks are executed.


### H-series acceptance audit — H-04 Compose volume correction (2026-12-14)
Independent deployment review found that Dockerfile provisions `/data` for UID/GID 10001 and runs the application non-root, but the default Compose bind mount `./solarpv-data:/data` can overlay that ownership with a root-owned host directory. Fresh deployments could therefore fail when SQLite/log/cache directories are created. Replaced the default bind mount with a named Docker volume (`solarpv_data`, optionally renamed with `SOLARPV_DATA_VOLUME`) so Docker initializes it from the image's correctly owned `/data` directory. Added an explicit, backup-first migration procedure for existing bind-mounted data; no existing data is automatically deleted or migrated. Commits: `32bfb82d8e3dab0f65244865bbc607dd9d0c0f47` (Compose) and `42f0237843de9215ed80a8fb6f1724870c9bd393` (deployment documentation). Static configuration review only; Docker build/startup and volume write validation have not been run. H-04 remains acceptance-pending until container runtime validation. H-01/H-02/H-03/H-05 runtime and platform checks also remain pending. Tests remain deferred under the 50-implementation checkpoint.


### H-series acceptance continuation — route and retention cross-check (2026-12-14)
Re-read current H-01/H-02/H-03/H-05 implementation modules and connected callers. Static route-decorator scan covered all 19 `thermoai/routes/*.py` modules: 69 declared route decorators, no duplicate HTTP-method/path pairs within those extracted routers. This is source-level evidence only; it does not instantiate FastAPI or include every `app`-decorated handler, so it is not a substitute for the live route-table check. Reconfirmed the Co-Pilot attachment sweep caller rejects linked `cache` and attachment roots before calling `sweep_attachments`; upload/delete route builders also reject linked cache/attachment directories. Re-read `cleanup_managed_artifacts` reference collection and deletion guards; no additional source correction justified by this pass. Rechecked deployment preflight's real-directory write probes, SQLite create/insert/integrity/close path, taxonomy compatibility checks and optional provider reporting. Runtime/OS checks remain outstanding. No tests were run or edited, consistent with the current testing deferral. H-01–H-05 remain acceptance-pending.


### H-series acceptance continuation — upload lock and middleware lifecycle review (2026-12-14)
Inspected the current chunk-upload cross-process lock implementation and its start/chunk/status/complete/cleanup callers. Confirmed thread-lock reference counts are released in `finally`; POSIX `flock` and Windows `msvcrt` paths release descriptors in `finally`; lock files are opened with no-follow where supported and checked for regular-file identity; chunk handlers re-read the manifest after acquiring the session lock; cleanup rechecks expiry while holding the same lock; spool writes are bounded to 1 MiB batches, disk-backed, flushed/fsynced, and promoted only after same-filesystem validation. Rechecked hosted middleware's raw-body exemptions against the exact upload and attachment route shapes, JSON declared/streamed size caps and body replay contract. No additional source change justified by this pass. Static inspection cannot prove Windows locking semantics or ASGI disconnect/replay behaviour; do not treat this as runtime acceptance. Existing test deferral remains in force; tests were neither edited nor executed. H-01–H-05 remain acceptance-pending.


### 2026-12-14 — B/F/H manual source and connected-component audit continuation
B-16 follow-up: annotated JPEG full-frame export now estimates source decode, per-band masks, conversion intermediates, RGB and Pillow canvas working memory before metadata/pixel allocation; rejects estimates above 512 MiB without resizing or changing OBB coordinates. Commits 7200631cc02113700a8670adafac1acab6a41351 and a97c493d76d0fc3aafbcbf43b0556b13549b0389. BigTIFF metadata fallback still cannot verify embedded camera metadata; tiled JPEG export and runtime memory profiling remain open.

F-02 follow-up: hosted chunked uploads accept CSV/TXT/XML/XMP calibration/POS sidecars with 64 MiB, UTF-8, non-empty and NUL-byte checks; hosted file picker exposes those types. Commits 8e2212d56f4df6eb89b3575fb1fd5621b331ee2f, 85c6497fd919896539e806617c842141ce8dc527 and 34a1019b7bf4dcc73cdfcc9a5587185ad92135b5. Raw-folder browser upload/grouping is still pending; already-hosted folders remain selectable. Existing semantic calibration parsers remain authoritative.

Manual connected-component review: re-read defect stitching, OBB geometry, inference tile-reader lifecycle, raster preview, detection actions, Co-Pilot support, negative-sample routes, chunk-upload lifecycle, retention and SSE/middleware. Component-wide cross-track checks and unique source-tile constraints remain present; no duplicate review mutation route found in the extracted route modules inspected. B-02 GDAL reader handles are closed by their producer after executor shutdown; the 0.5-second join only bounds the caller's wait and does not close those handles. No further safe code correction identified in these inspected components. This is static review, not a live FastAPI route-table or runtime test.

H-01–H-05 source-level recheck: spool/atomic promotion/lock lifecycle, cgroup quota-aware ONNX defaults, JSON body caps/replay, Linux deployment preflight and named-volume non-root Docker setup, and managed retention guards remain present. H findings remain acceptance-pending until Windows/POSIX locking, ASGI disconnect/replay, Linux cgroup, Docker build/startup/volume write and concurrent cleanup are executed. Tests were not run or edited.

Testing checkpoint: 8/50 since the F-04 history-selector baseline (was 6/50). Do not run or modify tests before 50. Remaining B/F/H work is explicitly separated into source implementation gaps and platform/runtime acceptance; do not mark B/F/H fully closed while raw-folder uploads, tiled JPEG, BigTIFF camera metadata verification or runtime acceptance remain open. M-01/M-02 remain not required; preserve the canonical 41-class taxonomy and thermal preprocessing defaults.


### 2026-12-14 — F-series connected-consumer regression fixes
F-02 fresh-session regression fixed: choosePath() previously chose the hosted picker only when a bearer token was already cached; a first-time hosted session could attempt the forbidden desktop tkinter browse endpoint. It now probes the hosted file endpoint through fetchWithHostedAuth(), prompting/retrying before opening the hosted picker, and falls back to native browse only for the explicit desktop-mode 404. Commit 927e40bdb41f6db16cdc35d22f55e12afeb62e3e.

F-04 Detect & Review OBB rotation added: ±5° controls rotate model detections in source-pixel coordinates, reject out-of-bounds geometry, and use the existing edit persistence path. Manual missed-issue drawings are excluded. Commit a89a4009e9d023edac1103a7410e591a480f1876. Browser runtime validation pending.

F-06 connected geometry guards: review canvas skips malformed polygons, OBB handles render only for four-corner geometry, invalid selection/initial zoom is guarded, and visible-page snapshots no longer throw while copying malformed polygon records. Commits 9d40e74e8a924dec0c8e7c1b9bdd80a0c34592ea, 8875a068a0736d2a390cbe04dfab725f43cfcdf6 and e745553572349f297ee75cd3735fbc31ce04d4eb. No tests or browser runtime executed.

Testing checkpoint: 11/50 since the F-04 history-selector baseline (was 8/50). Do not run or modify tests before 50. F-02 raw-folder browser upload/grouping remains pending; CSV/TXT/XML/XMP calibration sidecar upload is implemented. Runtime acceptance remains distinct from source implementation.


F-05 Co-Pilot start_detection approval now switches to Detect & Review, monitors durable SSE events on desktop with authenticated status-poll fallback for hosted/disconnected sessions, then reopens the completed result through the existing historical-run selector workflow. Non-completed terminal states are reported; no existing unsaved review is overwritten. Commit 8563c3edeb420997bdf35dc6f7663910df4723ae. No browser runtime or tests executed. Testing checkpoint: 12/50.


F-05 cancellation follow-up: Co-Pilot monitoring now sets the active inference job ID and enables the existing safe-cancel control while the job is running; the button is disabled/reset when monitoring exits. Commit 4079551ee423b0f793cf66af254862a3b8d0b6f1. No browser runtime or tests executed; checkpoint remains 12/50.

### 2026-12-14 — B-16 / F-02 implementation and H-series live acceptance harness

**B-16 — tiled annotated JPEG export:** replaced the full-frame Pillow canvas path with 1,024-pixel raster windows written to a temporary tiled GeoTIFF, then streamed through GDAL's JPEG CreateCopy path. OBB records are indexed only into intersecting tiles, avoiding a full detection scan for every tile. JPEG APP metadata is copied as bounded segments; EXIF, ICC and XMP are kept in their proper APP segments, and JFIF DPI is preserved when available. Source pixel coordinates are not rescaled. This removes the prior full-frame RGB/Pillow canvas allocation, although GDAL may still use internal codec buffers and peak memory has not yet been profiled. BigTIFF parsing now reads nested EXIF/GPS/Interop IFDs via tifffile and serializes them into JPEG EXIF; the nested pointer reader was corrected to use decoded IFD offsets, not TiffTag.valueoffset. BigTIFF metadata verification is now fail-closed rather than silently reporting success when parsing fails. Commits include tiled export [7062769](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/7062769b92f45cd92658be3ff24d80ce5ba9ab45), BigTIFF IFD handling [b4586bc](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/b4586bcbc4a78f7b9d3cedbcaf575df463733460), plus intermediate metadata/rational/APP marker corrections. BigTIFF fixture-based metadata round-trip verification and actual large-image export profiling remain acceptance tasks; do not call B-16 fully verified yet.

**F-02 — browser raw-folder upload and grouping:** hosted picker now accepts a local directory selection using webkitdirectory, preserves relative paths and original basenames, uploads files sequentially through the existing resumable chunk protocol, SHA-256 verification, status paging and cancellation signal. Added .pos sidecars to the existing calibration text allowlist and browser file filter. The server creates safe relative directories under the managed completion root, rejects traversal/reserved names/symlink and non-directory collisions, publishes files atomically without overwriting different content, and allows idempotent same-content retries. Completion responses include the top-level uploaded folder path so the hosted picker can continue from the grouped directory. COG output recovery after an interrupted completion is guarded. Commits: [folder upload UI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/113b8a026ecb2ab71eb3ebe1bc12f58af9017531), [atomic no-overwrite publication](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/238af19171325b53906e10eee390e3c857d77578), [POS server support](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/b7ff03f60edff4a95609f8d8dc9e45a50533adab), [POS picker support](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/fa2a5daccf0db6bb38b35b1ed0ed163e5e300030). Browser interaction and multi-file resume/cancel remain subject to runtime execution.

**H-series and full application acceptance:** added thermoai/runtime_acceptance.py and deployment_preflight.py --runtime/--docker. The hosted ASGI harness constructs the real FastAPI app, enumerates live method/path registrations, generates OpenAPI, checks middleware JSON body replay and outside-root rejection, runs POSIX/Windows native session locking, exercises cgroup CPU budget discovery on Linux, uploads POS/folder files through real chunk routes, checks grouping/basename preservation, traversal rejection, idempotent retry/no-overwrite behavior, and verifies hosted picker listing. Docker mode builds the production image, starts it with a named /data volume, verifies health, non-root UID 10001 writes, restart and volume persistence. Added CI runtime execution on Windows and Linux plus a dedicated Docker runtime job. Commits: [live acceptance harness](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/d972fa45e219c5d936ac32fe05e1302fb56eb860), [CLI integration](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/7b116b65b0a0e347a0f91417e0ed592930800058), [Windows/POSIX/Docker CI jobs](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/6cb6590f1ee609f42c8b1da96fef8bf46e9e5691). The push workflow was observed queued/in progress, but no completed job results have been inspected yet. H-01–H-05 remain acceptance-pending until Windows, Linux and Docker job results pass; Docker/cgroup behavior is not claimed verified based on source code alone.

**Regression corrections during this pass:** corrected a BigTIFF nested IFD pointer mistake (TiffTag.valueoffset is the field location, not the pointed IFD address); fixed upload path handling to retain source basenames and prevent overwrite; made Windows lock contention return retryable HTTP 503 instead of an unhandled OS error; and handled ASGI ClientDisconnect explicitly. The folder-upload JavaScript skipped-file counter was corrected from const to let. No test files were modified. The existing test suite was not manually invoked; push-triggered GitHub Actions status is tracked separately. Existing implementation checkpoint remains 12/50 unless the project register defines these as separately counted implementations.

**Still open after this pass:** (1) inspect Windows/Linux/Docker CI job logs and resolve any runtime failures; (2) create or use real BigTIFF fixtures with EXIF/GPS/Interop/XMP/ICC tags and verify exact metadata inventory/round-trip; (3) run large raster export under measured memory limits and inspect JPEG validity, dimensions, overlays and metadata; (4) verify multi-file browser folder upload/resume/cancel in an actual browser; (5) exercise concurrent upload completion/retention cleanup and POSIX/Windows lock contention. Do not mark the audit closed until these checks are complete.


### Demo installer correction
Same-version source refresh now stages and replaces the versioned application source instead of trusting the version marker alone (commit 1116c03d902c51a1d802df318b559bb37ef4f1f8). Persistent data and dependency installation behavior are unchanged. Windows execution remains to be verified.


### Connected-component regression follow-up
Windows restore: maintenance route connections now explicitly close (06fbfef); WAL checkpoint precedes rollback snapshot (83bd771). Docker acceptance rediscovers the published port after restart (22fece6). Cryptography constraint updated (94a04a2). Latest full run before these fixes still failed Windows restore, Docker acceptance and dependency audits. New run unverified. Remaining Section 7 consolidation and Torch/Pillow/filelock compatibility are open.


### 2026-12-14 — v2.1.10.71 security and Windows runtime continuation
- Reviewed commit eeeda621 CI and security jobs: Linux Python 3.10/3.12, Docker, static quality, YOLO26 and live hosted route/ASGI/upload checks passed. Windows live runtime failed when an application JSONL log handle outlived the TemporaryDirectory used for acceptance. The acceptance harness now unregisters/closes its own per-process temporary log handlers before directory removal (59c55ae). A fresh Windows CI pass is required.
- Dependency audit found PyTorch 2.9.1, Pillow 12.3.0 and filelock 4.1.0 advisories. Application requirements updated to PyTorch 2.14.1, Pillow >=13,<14 and filelock >=4.3,<5. Python >=3.11 is now required because the patched Pillow and filelock lines do not support Python 3.10. Windows discovery, launcher dependency revision, training/localization scripts, security and CI Python versions were updated together. Torch still uses CPU or NVIDIA cu126/cu130; cu128 wheel selection removed. No TensorRT installation was introduced.
- v2.1.10.71 package workflow now writes the requested versioned source archive only after Windows/Linux, Docker, YOLO and static checks pass. Runtime verification on the newly modified build, hardware CUDA/DirectML, Python 3.10 migration and installer execution on a real Windows desktop remain open until verified. No scanner finding was hidden, ignored or treated as passed.
- Section 7 complete line-by-line optimization/dead-code and full connected-component audit still requires additional review. Do not label all Section 7 defects closed from these dependency patches. Historical release audit files are unchanged.


### Section 7 review checkpoint — v2.1.10.71
- Removed four unused, UI-only settings schema entries: DETECTION.TileOverlap, DETECTION.UseCache, DETECTION.SaveDetectionInput and PATHS.ReviewExportFolder. GENERAL.TileOverlapPct remains the authoritative active overlap control. Old saved JSON keys are ignored when loading the current schema, not deleted from user files. Added regression assertions in tests/test_settings_labels.py (d5c0fdc, eaf60e7).
- Re-examined earlier PDF Section 7 candidates against current implementation: worker_host.py is a real headless service-state holder, not fake route decorators; api.py worker_mode dispatch still supports backward-compatible headless runtime. onnx_detector._output_names_cache remains read by inference and must not be deleted. retention.py prior claimed unreachable lines now contain active Co-Pilot cleanup; TRAINING.TrainDevice remains used to override Device. Those claims are superseded by the current source; no corresponding destructive removal.
- Windows Python discovery had redundant Python311 entries after raising the minimum supported interpreter; duplicate entries removed without eliminating 3.12/3.13 discovery (90d807f).
- Remaining Section 7 design decisions requiring migration and broader runtime acceptance: consolidation of independent SQLite ledgers and backup scope, redesign of disk-local AI secret encryption, AI Co-Pilot production feature gating, large historical repository asset archiving, and further extracted-router analysis. These are NOT marked completed. New CI/security validation is required; repeated pushes cancel previous runs.


### Continued manual audit — 2026-12-14
- 97504ae: fresh-process Torch verification after reinstall/fallback.
- 8d8a9e5, 6746e38, 1aa1f75: junction-aware discovery, worker database boundary validation before mkdir, reuse filesystem stat identity.
- 4ca05b1: verified credential reads and exclusive temporary files.
- 71ca1bd: raster cache identity and shared cleanup; 53bf058: reject non-regular training signals.
- These are source-reviewed fixes, not runtime acceptance claims. Full repository duplication review and runtime verification remain open; CI runs independently.


### Latest continuation checkpoint — v2.1.10.71 (2026-12-14)

Resume on main. Latest code checkpoint 19665f5477443b4ad85ed018cbd2575ec7df29a5. The user requests continuous manual line-by-line audit of all components and connected callers, fixing confirmed defects, regressions, duplication, runtime errors and worthwhile efficiency/feature improvements without waiting for individual approval. Preserve desktop/hosted compatibility, 41 classes, thermal preprocessing defaults, folder-aware mask and all three spatial-aware masks, including their supervision/loss algorithms. M-01/M-02 excluded. Do not claim full acceptance from source inspection. GitHub workflows run independently; pushes can cancel earlier runs.

#### Source changes since previous checkpoint (commit references)
- Installer: 01da8fe validates fresh Torch probe; b5ff842 adds probe test. 77089cf improves discovery filtering/order; 812e329 filesystem stat cleanup.
- Training control: c0722ae marker stat reuse, cancellation priority and pause/resume race; 70e559c tests.
- Thermal/raster: c81a4b9 iterable contrast, a63c157 tiling checks, 18d78f6 display profile cache, 8c5eadc explicit channel layout, d223cb6 tests, 9314935 preview alpha. 7f7911f thumbnails before copying and lossless PNG level 3 tiles (larger output possible; preview resampling may differ).
- Workers: abc234a owner/pipe cleanup, 685eed9 nullable progress/kind/owner checks, 4d48288 and 1271404 tests, fbf8fff and 832498e database alias/path checks, 65387cb native path equality.
- Backup/filesystem: 6c9377b nested connection cleanup and extraction size checks; b92decd validate generated archive against restore rules; 6d888d9 source connection cleanup; 1eefcfc owned partial copy cleanup (identity check does not eliminate all filesystem races).
- Dataset/georeference: fadb0c1 affine/CRS checks source-reviewed, GDAL round-trip pending; 50d0680 lossless PNG compression level 3, potentially larger files. Dataset staging/promotion already protects against incomplete published datasets.
- Metrics: 40b20a4 browser CSV download; 8c8395a finite numeric handling; 8f2e355 positional loss labels; 314d922 share links, 4b1cc27 browser share/revoke/copy; d14fdc1 CSV share introduced malformed declaration/duplicate source, corrected by d1c4637 (supersedes intermediate d469787). 5f848e3 exclusive telemetry temp files; afbdb7e missing batch index and progress clamp. 4b56522 epoch CSV identity cache (16 entries, 8 MiB file limit), incomplete rows and verified reads; 431f1f9 host/cgroup memory budget; 938b492 chart redraw/selection improvements; 9c3e50d summary-only histories. 826e477 browser CSV header protection; e86473a application token redaction; 79bcda5 disables duplicate raw Uvicorn access logs in both launcher modes; 19665f5 monotonic share expiry, directory identity, token format, revocation recheck and CSV header safety. Share links are process-local, one hour, maximum 128; restart invalidates them. External proxy logging still needs attention.
- Latest known earlier security workflow 49166786746 passed at d63c41e; CI 49166786770 had Linux version-consistency failure (509 passed, 1 failed, 2 skipped on each Linux job), Docker runtime health/persistence passed but version check failed, Windows cancelled, YOLO/static passed. d550e28 and e3923c9 corrected version/Python preflight markers. Later head workflow status not verified. Do not extrapolate earlier passes to current main.

#### Outstanding register (candidates, not all confirmed defects)
P01 VRAM-aware batch sizing; P02 CUDA AMP validation (preserve explicit settings/default until safe); P03 prefetch before iterator creation; P04 memory-aware workers; P05 validation memory; P06 telemetry runtime/concurrency and actual Ultralytics batch fields; P07 historical selection source guards verified, browser runtime pending; P08 browser/server CSV header guards implemented, test numeric/string values and injection; P09 share security source fixes implemented, endpoint/auth/concurrency tests pending; P10 read-only MCP metrics tools NOT implemented; P11 external proxy/support bundle token logging; P12 secret rotation crash/concurrency; P13 worker snapshot persistence races; P14 backup I/O efficiency; P15 upload resume efficiency; P16 historical asset archiving; P17 SQLite ledger/backup migration; P18 Co-Pilot feature gating; P19 installer edge cases; P20 verified filesystem helper callers.

#### Next action
P10: inspect thermoai/mcp_server.py SolarPVApiClient.request and SolarPVMCPService, _select sanitization, tests/test_mcp_server.py. Add read-only list training runs, live metrics, selected historical metrics tools. Client currently rejects '?' and arbitrary query strings; retain path restrictions and allow only separately encoded validated run_name on exact GET /api/v1/train/metrics. Preserve 2 MiB response cap, authentication and path-free explicit field allowlists. Bound returned history and clearly report truncation; no credentials or metadata. No new P10 commit yet. Then P11–P20 and broader audit; P01–P05 only if safe without protected algorithm changes.

#### Required regression recheck
Inspect actual source of recent string-replacement commits, especially training.py cache/summary imports, types and epoch count, web/index.html chart guard scope and JS syntax, metrics API compilation, telemetry callback fields. Verify connected tests and actual runtime, not just successful GitHub writes. B-16 BigTIFF fixture/large JPEG memory; F-02 real browser upload/resume/cancel; H-series Windows/Linux/ASGI/cgroup/Docker; georeference round-trip; backup restore; installer execution; current security and CI workflows. Full Section 7 and repository-wide line-by-line audit not certified. No verified release ZIP available yet. Historical 12/50 checkpoint is stale; reconcile testing register with subsequent test commits and user authorization for runtime verification. Update implementation log and handover as work progresses. Deliver SolarPV_v2.1.10.71.zip only after verifying artifact exists.


### Continuation checkpoint — P10/P11 (2026-12-14)
This section supersedes the previous next-action and P10 status. The user initially skipped P10, then explicitly requested implementation.
- ab80bd85271bd6a5bfaa493ac8d268242607cf40: Co-Pilot attachment upload cleanup on disconnect, cancellation and failure; successful files retained, filesystem error details hidden. Cleanup is best-effort; verify metadata ownership, atomic publication and disconnect tests.
- cc84d48fdeb54d7527e05def10d642a3c7ff9916: P11 diagnostics redacts metrics share tokens in messages, exceptions and historical support-bundle logs; preserves complete first log record and discards potentially truncated first record. External reverse-proxy access logs and runtime regression checks remain open.
- 4f41132313418cc7e8d41e172ad28938566025058f0832caa1cc11a: P10 implemented in thermoai/mcp_server.py: solarpv_list_training_runs, solarpv_get_live_training_metrics, solarpv_get_training_metrics. Reuses authenticated GET client, restricts encoded run_name query to exact historical endpoint, limits output to 100 epochs, filters nonfinite numbers, excludes explicit path/metadata fields. No new dependencies. Verify actual telemetry field names, numeric map shape, MCP registration, response privacy, invalid run names, truncation, and existing client tests. The 2 MiB upstream response limit precedes truncation; large histories can fail. P10 is source-implemented, not runtime accepted.
- Latest source checkpoint: 4f41132313418cc7e8d41e172ad28938566025058f0832caa1cc11a. No source changes were made in the two subsequent continuation turns.

**Next implementation: P12 — secret-store concurrency and crash recovery.** Inspect thermoai/secret_store.py and all callers/tests before changing key rotation or persistence. Confirm cross-process locking, interrupted two-file rotation, atomic writes, existing credential compatibility and recovery without silent data loss. Then continue P13–P20 and outstanding P01–P06/P11 checks as applicable. Preserve all four protected masks and connected supervision/loss algorithms, taxonomy and thermal defaults. M01/M02 remain excluded. Do not mark pending runtime acceptance or release ZIP complete. Separate implementation log synchronization and current CI verification remain pending.


### P12 source inspection checkpoint (2026-12-14)
Inspected thermoai/secret_store.py. P12 is confirmed open; no implementation or tests were completed in the subsequent continuation turns. Latest source commit remains 4f41132313418cc7e8d41e172ad28938566025058f0832caa1cc11a.
- set() generates a fresh Fernet key and independently replaces .ai_api_key.key and .ai_api_key.enc. Interrupted rotation or interleaved writes can leave an undecryptable pair.
- threading.Lock is instance-local, not cross-process or shared across instances.
- get() reads both files without size limits; has_value() checks existence rather than decryptability. clear() logs deletion failures without reporting them to callers.
- Existing exclusive temporary creation, fsync, verified regular-file reads and best-effort POSIX 0600 permissions should be preserved. Windows relies on application-directory ACLs. A colocated encryption key does not protect against full directory compromise.
- Proposed, not implemented: a single atomically published credential record with backward-compatible migration, bounded reads and cross-process serialization of set/clear/migration. Inspect all callers, tests, backup/restore and support-bundle exclusions first. Preserve existing credentials on migration failure; do not silently fall back to stale credentials after clear or rotation. Verify crash recovery and concurrent writers, including Windows. Do not introduce a new storage format until compatibility and exclusions are checked.
- Resume P12 implementation rather than repeating status-only responses. Then continue the outstanding register and connected-component audit. P10/P11 runtime checks, separate implementation log synchronization, latest CI verification and validated release ZIP remain open. Preserve all four protected masks, taxonomy and thermal defaults; M01/M02 excluded.


### User-directed deferrals
P12 (credential storage) and P13 (worker snapshot persistence) are skipped by explicit user instruction; neither is resolved or runtime accepted. Resume P14 backup I/O efficiency, then P15–P20 and remaining applicable Section 7 checks. Release acceptance remains pending.


### P14 partial — backup efficiency and recovery
Commit 8a7c81aeac709b3e2e6b21e0854eace03cd25564 stores already-gzipped evidence without recompression and retains rollback directory if rollback raises. ZIP size may increase slightly. Runtime tests not executed. Snapshot-consistent evidence inventory and redundant database validation review remain open. P12/P13 skipped by user. Release ZIP not verified.


### P14 follow-up
Commit ee8008364a8bf487965ac99d21bc385ed920c1cf streams job result fields from the read-only staged SQLite snapshot instead of querying live project records, and removes redundant pre-snapshot VLM integrity scan while retaining staged validation. Earlier gzip storage and rollback preservation remain. Full checksum verification retained intentionally. External evidence may still disappear concurrently; missing evidence fails backup unless explicitly allowed for safety snapshots. Runtime and connected test acceptance pending. Next P15 after regression review.


### 2026-12-14 — F-06 / H-01 / H-02 / H-05 source implementation checkpoint
- F-06: browser dataset/train/detect selectors now initially choose 1024×1024, matching GENERAL.TileProfile before async settings load; saved configuration still overrides. Commit 9433457119ff9de1319d4c643d92e2b70cc28615, test 1f19dc32ec0f9f1b69fa11c618ce8f7a7b36693e.
- H-01: Compose no longer restricts /tmp to a 256 MiB RAM tmpfs; normal container filesystem is disk-backed, persistent uploads stay under /data. Commits a29809d0ba7e3804345bef7835070d8855c8a88a and 2c0c736f06ff7f3ee2b8b23780eac2529e884f81.
- H-02: ONNX setting default and inference runner fallback now use 'auto' (CUDA→DirectML→CPU); saved explicit CPU remains unchanged. Commits dfbfefab5769195c7de6e93da2aa4d0a71cdd367 and 250bb61460f5380b66a75625cfceedcf00f1b21c; tests e045bfd1c62477097585737520ed61f8e46e0d8c.
- H-05: Detected raw-image copies can use source sibling (legacy default) or a validated project-scoped application folder. Fixed previous copied run-* directory validation mismatch that would reject valid images. Added conservative age-based startup cleanup for unreferenced completed uploads and managed backup archives; protects active jobs, references, symlinks, unknown files, and at least two most recent backups. Commits 1788ad2e3fb887ee6630b851b2d743e848e4f9d7, 4db6916ee8695a9b5793e22b57b17ddb1cf634c6, 9cef0fbd27433800d447878478d3f294e9d92c1b, c9ccb49fb59a7363a2d2d8f3861197f1d0f726ba, aa4ae6e98d06e6e0849ab1ca272b79cc3638af40, tests b8e4b7204b751c596b38cdfe2e4cab216205778f, e1565783e4f9197baaabcc1d12bdc16da15e126f, dea9232ea98989793cb80f154fdc820d0f6a7a0b, docs b45e2dc81c372e4e49ead1caca36188c49a281e5.
- M-01 and M-02 explicitly excluded; preserve existing taxonomy and preprocessing defaults. P12/P13 remain skipped.
- Pending: GitHub CI completion and actual desktop/browser, Windows, GPU/DirectML, and Docker runtime validation; M-04, M-05, Section 7, Roadmap 8/9/10/22–24 are not marked done. No verified v2.1.10.71 ZIP release from these commits yet.


### 2026-12-14 — Section 7 / P15 / H-05 continuation
- **AI Co-Pilot feature gate**: hosted deployments default `SOLARPV_ENABLE_AI_COPILOT=0`; desktop retains enabled-by-default compatibility. Explicit boolean env parsing, authenticated 404 guard over `/api/v1/train/ai/*`, AI attachment router not mounted when disabled, UI tab/settings suppressed. Backend 261d368, UI cf32914/0ee86cf, auth sequencing 30841e8; tests b1cfdad, docs 005b065. Endpoint definitions remain present in OpenAPI even when feature denied; full feature modular extraction is pending.
- **P15 browser resume throughput**: reuses first already-paged status result from localStorage resume; sends only missing 4-MiB chunks through three asynchronous workers, waits for all workers to settle before completing, retains cancellation and resumable state. Implementation 9feddcc; static guard test a28a98e. Browser end-to-end and mobile networking acceptance pending.
- **H-05 data ownership**: completed browser folder uploads write an exclusive ownership marker, and retention only removes stale directory trees if marker is valid and no active jobs/references exist. Upload write a76cd14, cleanup 2f34625, tests 3b9e8d9/56b70f2. Unmarked user directories are not deleted.
- **Section 7 historical PDFs**: three PDFs removed from active main tree at commit 31876de, preserved byte-for-byte in `archive/audit-pdf-references-2026-12` at historical commit 30841e8. Main source-release package no longer includes historical PDFs; Git history remains unchanged. Refer to archive branch for these references.
- **Pending and excluded**: M-01/M-02 remain explicitly excluded; P12/P13 remain skipped. M-04 multispectral ONNX pipeline, M-05 multi-service architecture, OIDC/RBAC, S3/GCS, database ledger consolidation, API router extraction and hardware acceptance remain open. No complete runtime certification or verified ZIP yet. New CI/security runs may cancel previous pushes; inspect the current head after all writes.


### 2026-12-14 — M-04 multiband implementation and CI failure corrections
- Model-specific four-to-six-channel ONNX OBB input is now supported without introducing excluded M-02 `ModalityProfile`. ONNX sidecar `input_bands` (one-based raster indices) and `input_band_ranges` (physical min/max after raster scale/offset) must exactly match the model channel count, otherwise fail closed. `thermoai/onnx_detector.py` 93e56df, `thermoai/inference.py` a88a5e0 and a7f2661, `thermoai/inference_job_runner.py` 60a9696. The existing three-channel pathway and fixed 41-class taxonomy are unchanged. Coverage tests 80e396c, documentation 10d3106. No representative multiband ONNX weights/hardware numerical-parity test yet.
- CI 49174727834 (head 10d3106): static-quality and Docker hosted acceptance passed, YOLO26 passed, Linux Python 3.11/3.12 each **529 passed, four failed, two skipped**. Identified four failures: one M-04 `_open_asset_window_reader` monkeypatch signature breaking cancellation propagation; two changed legacy ONNX uint8 error messages; one stale P-10 MCP tool-list assertion. Fixed code/caller compatibility 21fbc27, ONNX error contract 05aeb10, MCP test expected registry 2e10188. CI on those fixes not yet certified; new push validation required. Windows in earlier run cancelled by superseding pushes; not accepted.
- No source ZIP at this checkpoint is certified. M-01/M-02 and user-skipped P12/P13 remain excluded; production M-05/8/9/10, installer hardware acceptance and original PDF reconciliation remain incomplete.


### 2026-12-14 — CI acceptance, detached inference and Option 2 manual audit checkpoint

**Verified CI:** The latest tested commit `bae7ec96aec643a3c5ea6d6f521f6ba008be07d7` has successful GitHub Actions runs: CI [49175047310](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49175047310) and Security [49175047426](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49175047426). CI passed Linux Python 3.11/3.12, Windows Python 3.11, YOLO26 contract, Docker hosted persistence/health, static checks, and source archive packaging. Prior failed run 49174727834 (four regressions) was corrected in commits 21fbc27, 05aeb10, and 2e10188. Passing synthetic/automated checks is not a substitute for production hardware and real-site accuracy acceptance.

**Inference detachment:** `thermoai/worker_runtime.py`, `thermoai/inference_worker.py`, and `thermoai/inference_service.py` already compose and execute persisted jobs without constructing the FastAPI application. `run_training_worker.py` likewise executes independently. This is process isolation within a shared deployment, not yet a fully independent *remote* inference API. An independent host needs durable cross-host job ownership, common or object-storage-backed input/model/result paths, authenticated dispatcher/worker communication, worker status/health, and crash-safe reconciliation. Preserve desktop stdin persistent-worker support.

**Supabase architecture decision:** Supabase can provide Auth, Postgres job metadata, and Storage for raw imagery/models/results; heavyweight Python/GDAL/ONNX/GPU inference must run as a separately hosted container or VM rather than in Supabase Edge Functions. No live Supabase project, bucket, credentials or remote worker has been configured or tested. Do not claim Supabase deployment or GPU acceptance.

**Option 2 inspection:** Detect & Review uses `orthomosaic_with_raw_fallback`; the browser shows raw images primary + orthomosaic gap-fill. `InferenceExecutionService.execute` reloads persisted requests and resolves raw input paths; `InferenceJobRunner.run_detection_job` uses `run_orthomosaic_with_raw_fallback`, then translates raw/map detections to canonical review records, module associations and outputs. `InferencePipeline.run_orthomosaic_with_raw_fallback` runs raw images regardless of orthomosaic success, applies image-to-map registration, gap-fill and duplicate suppression, and retains unmapped raw images for review. Recent H-05 anomaly-output and M-04 multiband changes touch these same pathways; continue checking path boundaries, output folders, mapping reliability, review edit persistence and image ZIP consistency. End-to-end representative thermal raw/orthomosaic Option 2 validation is **not yet established** by this handover; avoid claiming it fully works until exercised.

**User requirements:** Manually audit every recent implementation plus connected components before and after correction; preserve existing canonical 41 classes, protected folder/spatial masks, training loss and thermal preprocessing defaults. Exclude M-01/M-02 and user-skipped P12/P13. Keep this handover updated with actual commits, verified test outcomes, remaining risks and acceptance boundaries. M-05 multi-service production extraction, hosted OIDC/RBAC, S3/GCS integration, Section 7 router/database consolidation and hardware acceptance remain open.


### 2026-12-14 — Hosting scope clarification and Option 2 corrective commits
- User clarified **Supabase was a question only; Supabase integration is NOT requested**. Do not add Supabase client libraries, database migrations, buckets, auth, Edge Functions, credentials, or deployment steps. Keep the inference execution boundary provider-independent. The earlier discussion is architectural guidance, not an implementation requirement.
- Option 2 manual inspection found two control-flow risks: `InferenceCancelled` thrown during orthomosaic processing was caught as a recoverable error; partial registration failure could leave stale mapped vectors and lose raw findings. Commit [af27d3d](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/af27d3d19dd9e476cc7e2e89fcd7bab4dff217eb) re-raises cancellation, discards partial map state on registrar failure, and falls back to original full-frame raw detections. Regression tests in [e6e9e2b](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/e6e9e2b853ed09020091c2961bce22d42749530a). These commits require current-head CI and representative raw/orthomosaic image registration acceptance before declaring complete.
- Maintain headless worker / portable-host compatibility as the architectural goal; do not conflate existing same-volume SQLite worker isolation with a complete remote inference deployment.


### 2026-12-14 — Provider-independent inference detachment and follow-up manual audit
- **No Supabase implementation**: per explicit user clarification, Supabase was only a question; no Supabase deployment, packages, authentication, migrations or object-storage integration is included in this implementation.
- **Hosted API dispatch switch** (commit [3a1716e](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/3a1716efc877a57dd6c9d42bce82204672f1ac92)): `SOLARPV_INFERENCE_DISPATCH_MODE=local|external`; default `local` retains the existing desktop/in-process warm-worker behavior. `external` is accepted only with `SOLARPV_DEPLOY_MODE=hosted`; the API persists/returns queued inference without spawning or claiming a local process. The existing Detect & Review routes, Option 2 workflow and persisted result/event schema are reused.
- **Safe queue persistence** ([31d7c95](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/31d7c957c2ecc685f5bcce04478e2f4ca40281f0)): preserve external queued jobs across API restarts, atomically cancel only jobs still in queued/queued status, and retain durable claims. **Important limitation**: external worker deaths are not automatically recovered based on heartbeat age or cross-container PID checks. API reaper explicitly skips external claimed workers to avoid false termination; manual, verified retirement is required after genuine worker failure.
- **Cooperative queued-job cancellation** ([cab9813](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/cab9813bb20a7b4324deace4e7eaaa7db3feef62)): JobLifecycleService first attempts atomic queued inference cancellation; running inference retains the existing safe cancellation-marker behavior.
- **Independent Python worker** ([f342c33](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/f342c3311d3814e7a1f0b8b4da0aa32e85db277d)): `thermoai.inference_worker --poll-queue` loops over transactionally claimed inference jobs with a unique owner, executes through the existing API-independent worker runtime and preserves terminal status. Graceful SIGTERM requests stop after the active job.
- **Optional Docker overlay** ([8b33200](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/8b3320004ea5ad22b98e1be13f2472a8e48c8d0d)): `docker-compose.inference-worker.yml` runs API and inference-worker on one Docker host, sharing the existing named local data volume and correct `/data/app.sqlite3` database. The worker has no exposed ports or API HTTP healthcheck. This does **not** implement remote cross-machine hosting. Documentation [3471b15](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/3471b15bdb7303f1345e182cdfe94b0af81606c8).
- **Connected tests**: hosted external mode, worker polling, desktop fail-closed mode, persisted claim/recovery and no-local-spawn ([bf08f92](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/bf08f928701e1b7c645a37c18653ef7dec6ecb06), [17c4bc7](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/17c4bc78e8d7136132bd3155abd5474939411a5b)). Locally **55 selected tests passed** with the new patch and **51 passed** before the queued-cancellation change; module compilation passed. Full local `pytest -q` exceeded execution timeout; these changes must pass GitHub Actions before release acceptance.
- **Option 2**: earlier control-flow fixes [af27d3d](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/af27d3d19dd9e476cc7e2e89fcd7bab4dff217eb) and [e6e9e2b](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/e6e9e2b853ed09020091c2961bce22d42749530a) preserve cancellation and original raw-image detections on registrar failure. **Real-site calibration, map alignment, review/edit persistence and export ZIP roundtrip remain hardware/data acceptance, not certified by synthetic tests.**
- **Scope**: M-01/M-02 remain excluded, P12/P13 remain user-skipped, canonical 41-class taxonomy and protected masks unchanged. No Supabase features added. Multi-host queue/storage protocol, OIDC/RBAC, model execution GPU performance and other roadmap/hardware acceptance remain open.


### 2026-12-14 — Option 2 raw-primary registration coverage (follow-up)
- Additional end-to-end *pipeline-level synthetic* regression [5479974](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/5479974cb9eb2c635fedf96c11f7f6bbdef30d54) verifies that a registered raw-frame issue becomes the canonical map issue, matching orthomosaic vector is suppressed, the unmatched orthomosaic vector remains as gap-fill, mapped raw is not duplicated in editable review, and original pixel-space evidence survives in `image_results`.
- This test passed locally on 2026-12-14, together with the previously selected worker/hosted/inference regression sets. It uses a deterministic identity homography and stub model; **camera calibration quality and real-site georeferencing accuracy are not validated**. Validate a representative raw-image/orthomosaic pair on actual data before production claims.
- New independent inference mode remains local-Volume only, no Supabase changes. Full CI must be evaluated against the final latest commit, not earlier cancelled workflows.

### 2026-12-14 — Authoritative audit baseline and Detect & Review scope
- Per user instruction, **SolarPV_v2.1.10.71_Updated_Audit.pdf** is the source of truth for audit scope, findings and implementation status, superseding the older deep-audit PDF. Reconcile future changes against it and update the PDF and this handover together; source inspection and actual test evidence are required before closing findings.
- The PDF and corrected source ZIP were delivered in ChatGPT. The two local corrections (external-dispatch backup restore guard and multiband normalization overflow protection) were reported as not yet committed to main. Reconcile those patches before marking GitHub current. Reported targeted runs: 55 and 31 passed; full local suite timed out; exhaustive line-by-line audit remains incomplete.
- **Detect & Review is not fully detachable.** Existing external inference execution is optional and same-host/shared-volume only. The Detect & Review frontend, review routes, result persistence, edits and exports still depend on the main application. Cross-host transport/storage, worker heartbeat and safe recovery, independent review service/UI packaging and representative end-to-end acceptance remain open. Do not describe process isolation as complete subsystem detachment.
- Preserve desktop compatibility, existing taxonomy, protected masks and thermal defaults. Supabase is not required; M-01/M-02 and P12/P13 remain excluded. Do not introduce a provider dependency solely to achieve detachment.

### Section 7 — training and export cleanup continuation
- User prioritizes Section 7 before roadmap and autonomous workflow. Removed duplicate ONNX destination guard (ada40d2), unreachable checkpoint selection branches and optional model registration (e37315c). Prior checkpoint selection correction 6d4d9a1 rejects missing/empty checkpoints and selects best/last. Source inspection only; runtime acceptance pending. Atomic checkpoint publication, metadata failure consistency, prefetch timing, full connected-component audit and remaining Section 7 design items remain open. Preserve masks, taxonomy and thermal defaults.

- Section 7 continuation bf0542c: stage checkpoint copy on destination filesystem and publish with os.replace; reuse existing worker context, use existing json import, defer completed metadata until model registration/lineage. Runtime verification, failed metadata reconciliation, collision policy and remaining Section 7 audit still open. No roadmap changes.

### 2026-12-14 — Section 7 backup/restore duplication cleanup
- Commit [4ed9f1e](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/4ed9f1e06de5bdb4de057ad1224d5c818739ac55) removes the second, unused managed-file enumeration in `thermoai/backup.py`. The restore path now builds `managed_paths` once from the configured files, optional VLM pattern-memory database and manifest-backed inference evidence, with the main `store.path` retained as the database target. Inspected validation, pre-restore snapshot, rollback and replacement consumers; all still use `managed_paths`.
- **Manual/local verification:** the touched file compiled successfully; `tests/test_backup_restore.py` and `tests/test_managed_retention.py` passed locally (**13 passed**). Tests were executed but not edited. No migration, database format, external storage, taxonomy or other roadmap changes.
- **Open Section 7:** consolidation of genuinely separate database ledgers only with a safe migration and backup/restore compatibility plan; Co-Pilot production gating; API and frontend code deduplication verified against callers; complete connected-component and desktop/hosted runtime acceptance. Credential-storage redesign remains user-excluded (P12). Do not mark Section 7 complete.

### 2026-12-14 — Section 7 / Make Data resume (v2.1.10.72 incremental)
- Committed 0dca5868b4d4269292ed65c8b78cab6c5c7c49ca: validation now checks generated PNG dimensions and format before Image.verify() in a single image-open context instead of opening every tile twice. Integrity checks and the error contract remain unchanged.
- Manually inspected dataset-builder staging, image/label writing, pre-promotion validation and associated tiling/index call paths. No taxonomy, masks, model, paths or output formats changed. No new runtime tests executed. Continue auditing Make Data geometry preflight and repeated decode work. Section 7 remains open.
- Incremental release label: SolarPV_v2.1.10.72. Archive validation is independent of the source commit.

### Training audit A-series continuation
- A10/A13: 7c8b23a2e43ad6568fbc0e7184965bedd0b52f65 — atomic run metadata publication, reuse initial metadata, remove redundant mkdir.
- A11: 8ca45073b5c54d9ca5d981155f8326d7adf0d209 — cache validated group mask templates, copy per image to preserve mutation isolation. CPU optimization, not a claimed VRAM reduction.
- A01–A05/A09 already addressed in inspected main source. A06–A08/A12/A14 remain open pending worker, pinned loader and database verification. No runtime tests executed in this pass.

### Training audit continuation — A07/A08/A12
- A12: 704d3ba5b65794a99ee310e3aedb4470af34a5f1 — filter Mosaic buffer by existing supervision group, avoiding repeated full compatibility set allocation.
- A07: 9d5d0f16d08d7fce94f5e73aa92d748d245c9e45 — inspected pinned Ultralytics v8.4.231 data/build.py; InfiniteDataLoader iterator is lazy; guard against changing active iterator prefetch.
- A08: ea48e758f206765782426c4094e76be3be3b7305 — split estimated prefetch allowance between persistent training and validation loaders. Minimum factor remains one; no hard RAM cap or measured VRAM reduction claimed.
- A06/A14 remain open. No runtime tests executed. Continue worker lifecycle and transactional finalization audit.

### A06/A14 training finalization checkpoint
- A06: 2374e5cb1b8a56f26f1bc802328c96cc251ed136 — explicit persistent loader and adapter cleanup.
- A14: 2de80a015875243e4d899400470f233418f82593 and f03aed59df7e532532c1ae6ec41085d56807ba1a — explicit shared SQLite connection for successful training registration, lineage and terminal state. Filesystem artifacts are not transactional; cancellation finalization and rollback runtime acceptance remain open. Review transaction duration (checkpoint hashing) and post-commit snapshot failures. No runtime tests run.

### Make Data manual audit continuation
- 96f853f0b79b6310098906296005c0164ae708af: remove unreachable negative tile branch and redundant label newline condition.
- 8de0872d62cf1f345c0a5e472b66615c0fd00e55: validate final YAML path before publishing staged dataset; remove duplicate manifest key.
- 8527e0e78a423752c0bbce8bd93806603102234c: write GSD and YAML in one operation.
- Next: repeated geometry preflight and generation, raster reopen, concurrent publication and connected callers. Preserve partial-issue counters and disk guard accuracy; no runtime tests executed.

### Make Data geometry and raster audit checkpoint
- 6ce1a1463ff2bf91cde6b9f9aeafb644885c2568: skip empty preflight windows during generation.
- 32cec596d1a456ba4fae39e018763d9a8cfd03b4: reuse polygon coverage predicate.
- b33e19cf451ca73d31de86b10e71d14f585d8afb: reconstruct rasterio CRS from inspected metadata without reopening raster; custom CRS WKT equivalence requires acceptance.
- Remaining: repeated nonempty intersections, concurrent publication, connected callers and runtime acceptance. No tests or benchmarks run.

### Native CRS preservation correction
Supersedes b33e19cf451ca73d31de86b10e71d14f585d8afb: e64f762bbdf20cd12c5e88671f4204e0d81e5ed2 captures native rasterio WKT in AssetInspection; 19331ce8b7fdb4f0d4569f31d581ae23e8b13f9e reuses it in Make Data. Each orthomosaic retains independent CRS. Existing coordinate transformation unchanged. Additive optional inspection field; connected serialization and runtime acceptance pending. No tests run.

## Workflow, Co-Pilot and MCP continuation (user priority)
Pending: background Make Data jobs with progress/cancellation; idempotency and recovery; direct MCP single/batch Make Data; Co-Pilot shared service integration; dataset-to-training; live metrics recommendations; training-to-detection; review mutations; end-to-end approval-controlled orchestration; connected manual audit and runtime acceptance. Existing MCP training/inference/metrics/job controls are present; do not duplicate. Synchronous Make Data exceeds MCP default 8-second timeout. Preserve native per-ortho CRS, taxonomy and desktop/hosted compatibility. Recent Make Data commits 196af5dbc57cd2735c7d2c5e9591a4419f996c25, b053e891dbf9225ed7391938f01321c0054829cc, 7793e1fe13bd13046e60719677a410724856a45c. Reservation stale recovery and connected acceptance pending.

### Release checkpoint v2.1.10.72
8324ae84bb76c5b8b93f25d8d52ebba82ea76498 replaces mkdir reservation with existing filelock dependency (OS-backed local locks; network filesystem semantics require verification). Package and core version incremented. Workflow/Co-Pilot/MCP implementations remain pending; no full manual audit or runtime acceptance completed. This is an interim source snapshot, not a completed workflow release.


### 2026-12-14 — v2.1.10.73 Make Data workflow integration (interim, source-level audit)
- Starting source revision cb2518776e1a29d72afbe8c164dba611eba79f1a (v2.1.10.72). Added native-CRS preserving asynchronous single/folder Make Data with cooperative generation/preflight/staged-validation cancellation, phase progress, persistent job result, and new browser progress/cancel controls. Existing synchronous desktop API remains.
- Connected components: thermoai/dataset_jobs.py, thermoai/dataset_control.py, thermoai/routes/dataset_build.py, thermoai/dataset_builder.py, thermoai/api.py, thermoai/store.py, thermoai/job_lifecycle.py, thermoai/web/index.html; no new competing tile/model pipeline.
- MCP tools solarpv_start_make_data, solarpv_start_batch_make_data, and solarpv_train_from_make_data_job use explicit user elicitation and existing API/service contracts; Co-Pilot stages the same actions for approval. Added POST /api/v1/dataset/jobs/{job_id}/train, reusing the existing training entry point only after a fully completed dataset and path verification. No auto-training without approval.
- Manual source-review corrections: avoid eager raster import on API startup (6b04afa, 9776c3d, b6568c1); atomic cross-process dataset job reservation (dbb82b0, 00967d0); PID-identity recovery (05139ef, d9fc245); hosted derived-output confinement (a1bde26, f7f899a); Windows reparse-point discovery guards (595889f); API Make Data request imports (42147df); safe failure on worker bootstrap (d6ffa16); cancellation during discovery/staged validation (e8ed5a7); correct persisted job status URL (8fec6eb); preserve partial batch outcomes (95738f5); reject linked cancellation marker (2f316e5).
- Release version set to 2.1.10.73 in package metadata and core module. This is interim, NOT an assertion of complete workflow implementation or full acceptance.
- Open: full approval-controlled multi-stage autonomous orchestration including training-to-detection, review edits and metric-triggered recommendations; idempotent retry/reconciliation; distributed/remote workers; browser refresh resume; Windows/POSIX/Docker/ASGI and representative site/hardware acceptance. In-process daemon dataset workers cannot resume after crashing; stale jobs are marked interrupted. Cancellation of a batch cannot roll back already-published site outputs. Test suite untouched and not executed this pass; manual review is not runtime acceptance.
- Preserve 41-class taxonomy, all protected masks, independent native per-ortho CRS, thermal defaults, loss algorithms, live metrics/CSV, GeoJSON and desktop compatibility. M-01/M-02, P12/P13 and Supabase excluded. Do not certify release ZIP solely because GitHub can produce a source snapshot.

- Follow-up source review commits 0ad61f3, 8f4478e and ba8d68e: clarified cancellation-file cleanup ownership, confirmed independent GeoJSON input CRS vs orthomosaic native output CRS, and rejected mismatched single/folder job request types. No runtime tests or certified archive claim.

### 2026-12-14 — Review/MCP continuation (source-level only)
- ab2627f: dataset worker shutdown admission and execution-time path revalidation.
- f1c5c5b, cbf3de2: completed-job Co-Pilot pagination and direct bounded MCP detection listing.
- 94e6eab, bf95a07, b0b1eb3: lightweight VLM job metadata, approved shared crop-analysis endpoint and direct MCP tool.
- fe72ea5, 09ce92a, f6fbbcf: completed-job review guards and direct approved single detection reclassification/exclusion.
- Preserve one integrated hosted/desktop application, existing review services and taxonomy. Hosted AI remains opt-in.
- Pending: direct VLM proposal-ledger integration, batch/add review tools, training-to-detection, full workflow recovery/idempotency, connected-component audit and runtime acceptance. No runtime tests executed or new release ZIP certified in these passes.


## Full repository audit restart — installation to VLM GeoJSON
User requires manual line-by-line source and connected-component inspection, correction of partial PDF findings, and hosting support throughout. Baseline SolarPV_v2.1.10.71_Updated_Audit.pdf; reconcile against main. Sequence: installation, hosting, startup, inputs, Make Data, training, metrics, models, detection, review, Co-Pilot, MCP, VLM, final GeoJSON/export. Single integrated deployment; preserve desktop, native CRS, taxonomy and masks. No Supabase; M01/M02/P12/P13 excluded.
Recent commits: 7bb2ec2 validates batch classes before proposal consumption; a329886 correlates proposal and batch ID; 280209a bulk payload synchronization; a067507 streams result rows (cursor/update acceptance pending). Proposal failure recovery remains open. d469c01 defaults Docker port to loopback; 1e7b0a5 reuses verified Torch; 6864358,1ea9283,3be94b4,ba8a1e2,7eb5990,6ae76ff,4d4e5d1 align Windows installer versions to 2.1.10.73. Next: source installer concurrency/rollback, remaining dependency installers, explicit hosted CPU/GPU profiles. No new runtime tests or certified ZIP. Full audit incomplete; implementation log still needs reconciliation.

### H02–H04 closure (user-directed)
H-02, H-03 and H-04 are CLOSED for implementation tracking. Hardware/runtime validation required: actual accelerator execution and fallback, SSE behavior under hosted load, and Docker detached-worker inference/restart/cancellation. Track these acceptance checks under C15; closure does not certify hardware or runtime results. H-01 and H-05 are unaffected. Continue C01/C02 source audit and correct any newly discovered regressions.

### Mandatory implementation audit gate
For every implementation, inspect the target and connected callers, callees, shared helpers, configuration, API/UI/worker contracts and applicable tests before editing. After editing, re-read the actual committed source and affected components; check syntax, imports, undefined names, signatures, data contracts, error paths, resource cleanup, concurrency, regressions, duplicate logic and especially runtime errors. Correct discovered defects before advancing. Execute applicable validation when available and record exact results; distinguish source inspection from runtime acceptance and explicitly record unavailable environments. Preserve existing functionality and desktop/hosted compatibility. This gate applies to every stage C01–C16, including cleanup and prior fixes touched by new changes.

### Roadmap 3 raster infrastructure — current checkpoint
Full repository audit resumed; demo-specific prioritization superseded. Do not manually trigger or rerun CI; automatic push workflows remain unchanged. No further test edits without instruction.
- Existing persistent reader pool retained. 29c1c93 waits for active readers and cleanup before returning; c68772c prevents cross-process cache reuse.
- 486d2de band-wise high-precision normalization; ea63d01 validates native dimensions, CRS, transform and window bounds; a49f4ad budgets prepared tile buffers; 4f2f16c skips fully invalid tiles even with zero coverage threshold.
- 4b1847e adds two regression tests before the no-CI instruction; results not verified.
- R3 remains partial: inspect scale/offset overflow, map cache lifecycle, all raster consumers and CRS propagation. Large-raster and concurrent memory acceptance unverified; 256 MiB prepared-buffer target excludes GDAL/model/temporary allocations. Cancellation waits for active I/O. No runtime certification or release ZIP.

### R3 implementation closure checkpoint
R3 CLOSED for source implementation tracking; C15 runtime acceptance remains outstanding. Persistent readers, strict windows, nodata filtering, prepared-buffer budget, application-specific cache admission/drain and per-asset native CRS/WKT propagation implemented. Latest CRS chain: 6b30cc0, 830f15e, 4aa9a77, 041b382, af93e50. Cache lifecycle: 2a9af87, ed2f79f, ef8fe8c, d7376c9, 797c131, c9ce972, 892ce1e. Earlier source corrections: 99af2ba, 990be9e, 7d0cc38, d4edf83, b756338, 0cf087a, 6373c13. No further precision enhancements requested. C15: verify large/BigTIFF, concurrent memory, native CRS round trips, actual GDAL release, shutdown with stalled I/O, application restart and process isolation; do not claim fork safety or runtime certification. No manual CI or test edits in this pass. Automatic push workflows unchanged. Continue next applicable roadmap item; fix any newly discovered regressions.

### R6 filesystem security checkpoint
Source hardening: f7aab51, 72f82bd, a03df13, 39d2bf2, fe645e8, 0b906e3, 0689ddc, 4d17c14. Existing path jail and archive allowlist retained; private POSIX storage checks, junction rejection, restore containment and staging cleanup strengthened. R6 remains partial pending complete connected-path audit, Windows ACL/ownership acceptance, crash orphan cleanup and concurrent replacement threat review. Multi-tenant isolation deferred until multi-tenancy is introduced. Make Data sync routes invoke service path validation; full Make Data audit remains next. No manual CI or test edits.

### 2026-12-14 — R4/R5 connected-source corrections (after e29337b)
- R4 8741cf2a3bf74b9a6588f5c5f2902586f83bb905: upload cleanup now recognizes only managed assembly partial names and excludes files whose upload session still exists. Manifest writes use unique exclusive temporary files with cleanup on failure. This fixes specific cleanup and staging bugs, not all concurrent-upload acceptance.
- R5 dbfe5d18020c0648d2511cc67d863f6d6860212c: tile-to-parent OBB conversion uses dataclasses.replace, retaining all optional metadata and class index.
- Connected checks: upload locks, quota, spool/finalization/expiration/status, OBB validation, class-aware deduplication, tiling and run_asset caller. Post-commit source fetch verified both changes. No runtime test or manual CI run; git clone unavailable due DNS. Windows/POSIX contention and rotated/real-site acceptance remain C15.
- R1 API modularization and R2 independent workers are not claimed closed: api.py still has route/service closures; worker health, crash, cancellation and timeout contracts require complete reconciliation. R3 remains source-closed. R4/R5/R6 remain open; taxonomy, native CRS, masks and desktop/hosted contracts retained.

### 2026-12-14 — R6 linked-cancellation and FIFO replacement fixes
- d029d064219557e09a726d89ad7f5a149c04901c (thermoai/inference_worker.py): cancellation exception handling uses is_regular_nonsymlink_file() rather than Path.is_file(); avoids following a replaced cancellation-marker symlink and matches safe cleanup semantics.
- 0b92f47fd44157420dea70cc3b38c4d0a9c47854 (thermoai/filesystem.py): verified read-only file opens now add O_NONBLOCK when supported; POSIX regular-file semantics are unchanged, but a swapped-in FIFO cannot indefinitely block before the existing descriptor identity check. Windows does not expose O_NONBLOCK through this path; platform acceptance remains C15.
- Connected source: inference_worker cancel marker creation/cleanup and worker runtime, filesystem file descriptor open/copy/hash helpers, backup archive and upload read callers were inspected; source fetch confirmed the updated targets. Existing link/reparse and inode identity checks retained. No manual CI or test modifications; no runtime certification.
- R6 remains source-audit partial: linked ancestors/ownership across all remaining paths, Windows ACL, archive/restore race and adversarial concurrent replacement acceptance require more review. Runtime-only tasks belong to C15 and do not certify implementation. R3 source remains closed; other original R1–R6 source gaps unchanged.

### 2026-12-14 — R1/R4 source follow-up (main 112852e)
- R1 5c6a2b90178482dccec3a1ee3f8e5d72fd9bf961: moved excluded hard-negative export POST from api.py to existing negative_samples router with explicit store/app_home injections; retained route, request/response, exception classification and technology-specific output paths.
- R1 05ea537b49c078212df21453b718dca0cda91225: extracted four read-only inference result/summary/status and VLM project-pattern routes into routes/detection_status.py, with explicit store/app_home/ledger dependencies. Existing URLs, evidence restoration and response structure retained. api.py reduced from 3433 lines before these extractions to 3350 lines. R1 still partial: many AI/training/detect/export routes and service closures remain in application composition.
- R4 112852e20ed63c0192280bcdf83ec7d5b686a4bf: resumable chunk-status inventory is now inspected under the same per-session cross-process lock as chunk write, completion and TTL cleanup; concurrent finalization cannot remove the staging directory mid-scan. Existing bounded pagination, chunk byte counters and status output unchanged. Status may wait for active completion on a single-host filesystem; full multiprocess/browser concurrency acceptance remains C15.
- Post-commit source fetch inspected the modified API registrations, new detection_status router, relocated negative-sample endpoint and upload_status indentation/return. No confirmed duplicate route method/path among these moved handlers. Full app FastAPI route-table, import/runtime, ASGI, Windows, Linux and real-site tests are not certified. Automatic push CI observed latest 112852e jobs pending; previous rapid-push CI jobs were cancelled. CI was neither manually triggered nor rerun; tests not edited.
- Source status: R1 partial; R2 partial; R3 implemented/source-closed; R4 partial; R5 partial; R6 partial. Never claim runtime acceptance or all roadmap requirements closed without the remaining source and end-to-end checks. Track hardware/runtime validation independently in C15.

### Current user-directed priority — R1 deferred; R2–R6 and F01–F06 active
R1 API modularization is deferred by user direction. F01 authenticated image/download helpers, F02 grouped resumable uploads, F03 tile cache cleanup, F04 rotation and history, F05 approval and job monitoring, F06 geometry guards have existing source implementations. Current targeted inspection covered authenticated image/download helpers, folder upload loop, rotation handlers, native cache cleanup and Co-Pilot approval handler. Commit a526fa3de0b7e0ce03aeee616d33a11d0587fc1f adds cancellation to upload status pagination and rejects malformed/non-finite rotation geometry. No duplicate feature implementation. Full connected-component audit and browser/runtime acceptance are not complete; do not mark F01–F06 fully verified. R2/R4/R5/R6 remain partial; R3 source-closed. No tests run or edited in this execution.

### R4–R6 connected-source follow-up
- eb3e3ab and 668dd5b: reject linked cleanup roots before resolution; handle PathBoundaryError (ValueError) in cleanup.
- cae9ffa: reject all Windows name-surrogate reparse tags while retaining non-surrogate cloud placeholders.
- 89245de: reject non-finite polygon coordinates after inverse model scaling.
- Inspected session/quota locks, manifest validation/publication, expiry, completion destination and chunk reads; shared filesystem helpers, tile window generation, padding masks, affine mapping and class-aware tile NMS. Existing implementations retained. R4/R5/R6 remain partial: complete caller audit and concurrent/rotated/reference/Windows runtime acceptance not performed. R1 deferred; no test edits or manual CI.

### F-series further manual frontend inspection
3512b9c: guard active inference monitoring and dirty review identity; remove duplicate snapshot. f375557: historical reopening respects dirty state. Inspected authenticated fetch and five image callers, streaming download fallback, hosted folder/resume flow, native tile release, review save/reopen and Co-Pilot monitoring. F01–F06 source features present; targeted frontend audit performed, complete backend connected-component audit and runtime acceptance not certified. No manual CI or test changes. R1 deferred.

### R11/R12 connected-source checkpoint
1be7a10: revalidate index directories, retry failed metadata, persist unexpected traversal failure. 374b024: remove generated backup download after response. eb7a35b: fence superseded scan publication and root failure updates. Inspected index service and routes, store recovery/backup, maintenance routes and backup retention helper inventory. Remaining source gaps: scan publication failure reporting, cross-process admission, POSIX case-sensitive root key migration, training metadata/history and retention reconciliation. Tenant isolation deferred; no runtime tests performed. R11/R12 remain partial.

### User-directed R11/R12 scope closure
Remaining POSIX case-sensitive root-key migration, stronger cross-process indexing admission, publication-failure status recovery, and further training metadata/job-history/retention reconciliation are explicitly deferred by user direction. Tenant isolation remains deferred. R11/R12 are closed for the current implementation scope, with these exceptions recorded as deferred, not fixed or verified. Existing implementations and commits 1be7a10, 374b024, eb7a35b retained. Runtime acceptance remains C15; no tests run. R1 remains deferred.

### User-directed R13 exclusion
R13 (Geo-NMS and camera-pose-aware suppression) is not required for the current scope. Skip further implementation; retain existing suppression and geospatial functionality unchanged. This is a scope exclusion, not a claim of implementation or verification.

### R13 revised scope — implemented and closed for source implementation
Supersedes previous R13 exclusion: user requires Geo-NMS and ground-coordinate duplicate suppression only. 71337c0 adds optional validated native affine ground geometry to existing spatial NMS, preserving pixel output and aliases; 62f9a3c wires orthomosaic and registered raw-frame NMS; 27ff4bb wires raw/ortho gap-fill comparisons. Inspected tile mapping, NMS class/provenance handling, consensus and fusion coordinate contracts. Native CRS units (geographic degrees where applicable), not geodesic distances; no cross-CRS fusion introduced. Camera-pose additions, footprint extensions, threshold benchmarking and image-space comparison are not required. Existing overlapping-tile functionality retained. R13 closed for requested implementation scope; runtime acceptance not executed, C15 remains separate.

### 2026-12-14 — Legacy 27-item matrix current-source reconciliation
See docs/ROADMAP_27_CURRENT_RECONCILIATION.md for all 27 statuses and the scope exclusions. New commits: c5e091f (run-scoped native CRS/WGS84 coordinate lookup), 014a4e3/2603ba0 (XYZ layer controls and filter sync), abd7bd0 (Co-Pilot active-job isolation, 12 concurrent tile fetches), 44e77ee (dynamic 128–256 decoded tile cache and spreadsheet-safe review CSV), 5087a78/fad2cca (hosted data-root checks on image and tile/coordinate routes), 35d3cfc/4571c4b (regression tests), a4043e2 (overlay layout), 5f6cba9 (raster errors), and prior f412f78 (MCP approved experiment comparison). Current source status is distinct from runtime acceptance; the latest-head CI and real browser/GPU/site checks are not certified. R1, R8–10, extra R11/R12 refinements and non-required R13 features remain excluded/deferred.

### Hosted 401 refresh follow-up
- fe958c61df8081e30ebd449e9d142c9117258253: when an initial hosted request receives 401 with a cached token, invalidate only that attempted token before prompting so the cached token is not silently reused; parallel requests share the existing prompt.
- b7ba264b0b9d628587f01e3ff49d569463f9475e: a rejected retry clears only the token it used, preserving a newer concurrently refreshed token.
- Frontend JavaScript compiled with the function parser; isolated stale-token 401 retry was executed with a mocked fetch and verified the old token was removed before retry with the new token. Full browser and ASGI runtime acceptance remain C15.

### 2026-12-14 — Hosted queue and CI/security remediation (active)
- User requires four hosted queue enhancements: show live queue positions and active jobs; cancel queued inference; prevent duplicate inference submissions; coordinate GPU training and inference. Preserve local desktop and one-host SQLite worker architecture. **Implementation in progress, not completed.**
- Last completed main CI on 7bc1bd3 (run 49203310923) failed on Linux/Windows: legacy upload orphan partial filename expectation, dataset lock sidecar test assumption, deployment preflight version check on dataset_builder.py, outdated MCP tool set, raster scaled overflow acceptance; Windows also source installer requiring Run_Installer_Locked.ps1 after staged copy. Docker build, route/ASGI/path/upload acceptance succeeded but outer preflight failed solely from dataset_builder.py version marker. Static Ruff/mypy and security workflow (49203310917) passed.
- Correct defects rather than weaken security: retain UUID-qualified orphan deletion and permanent lock file; update stale tests accordingly; fix raster finite display overflow; audit Windows installer copy/missing prerequisite; adjust MCP expected tool inventory.
- Runtime acceptance stays independent from source review; latest-head CI must pass before claiming cloud hosting ready.


### 2026-12-14 — Hosted inference queue, test reconciliation and CI remediation
- **Delivered source:** SQLite durable external inference enqueue with exact-project semantic duplicate suppression, separate run for different settings, FIFO by database insertion sequence, queue positions/totals, and one shared training/inference GPU claim; cancellation before claim uses existing atomic lifecycle service. Commits: ec718c40, 952820b9, b73502d1, 91c059e4, c89a9404. The queue API is `GET /api/v1/queue/accelerator` to avoid collision with dynamic `GET /api/v1/jobs/{job_id}`; only independent hosted inference workers use this external enqueue path. Desktop dispatch remains unchanged.
- **Delivered web UI:** Detect & Review now displays GPU running/waiting totals, own queue position, and an expandable active-job list. It polls while relevant and uses text-only safe DOM updates (13dd9678).
- **Regression additions:** New tests exercise semantic dedupe, FIFO with same timestamp, cross-SQLite-store concurrent request admission, pre-claim cancellation, training/inference GPU exclusion, hosted queue API authentication/status and lock contention (f87895e, 017bab4, e3c1f59); static browser UI test updated (fa170c4).
- **Older CI failures reconciled:** last completed original build 49203310923 (7bc1bd3) showed five Linux tests failing, Windows five tests (including missing installer fixture), and Docker preflight version-marker error. Production bug fixed: reject raster scaled float64 values beyond float32 display/model capacity as NaN (189daa8e); restored dataset builder version marker (af77e5d). Stale fixtures updated without weakening production guards: orphan partial UUID filename (75440e4), persistent publish-lock artifact (6701308), Windows required PowerShell launcher source fixtures (ba47ddc), MCP tool-inventory assertions (2933ac9). Release ZIP filename now follows the package's authoritative version instead of v2.1.10.71 (ba0c1ca).
- **Verification:** Source-level reviews and JS parser succeeded, but do **not** mark latest-head CI/security, real cloud GPU, full Windows, concurrency under load or actual-browser acceptance as passed until corresponding workflow and live system evidence is available. The earlier security workflow 49203310917 passed. Multiuser projects/accounts/RBAC and training-job queueing are not implemented; hosted instance currently shares a bearer token and data workspace.


### 2026-12-14 — Queued model-identity regression follow-up
- **Source** 95490cb5659a2566f865e496ea12b2abfdef2428: hosted active-request deduplication now requires both semantic request equality and the original run's model_version ID. If the model artifact changes in-place and produces a different registered model version, a new queued job is created rather than incorrectly reusing the old one.
- **Regression** 3c95a9b399374e69a028675b86ca2da565446970: the hosted HTTP queue test mutates the checkpoint at the same file path, verifies independent queued job IDs, and checks updated queue positions/cancellation.
- This does not grant independent user permissions. Keep the hosted deployment under a trusted shared token until individual authentication/RBAC is implemented. CI/security acceptance on the latest head remains pending until successful workflow results.


### 2026-12-14 — Confirmed full CI + security acceptance on source checkpoint 53f8f9e
- [GitHub CI run 49205454617](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49205454617) **SUCCESS**. Ubuntu Python 3.11: 552 passed/2 skipped; Ubuntu Python 3.12: 552 passed/2 skipped; Windows Python 3.11: 549 passed/5 skipped. Docker hosted runtime and named-volume non-root persistence PASS; YOLO26 runtime tests PASS; Ruff/mypy PASS; release archive packaged as SolarPV_v2.1.10.73.
- [Security run 49205454636](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49205454636) **SUCCESS**. CodeQL Python/Actions, Bandit, dependency audits (inference, training, localization, Windows DirectML), and security-boundary regression suite PASS.
- Runtime acceptance now establishes one-host Docker startup, FastAPI route table, real HTTP/ASGI upload behavior, non-root volume ownership, and restart persistence on GitHub-hosted Linux. This is **not** live GPU training/inference validation, multiuser RBAC, concurrent browser editing validation, on-prem Windows installer acceptance beyond covered tests, or a public HTTPS deployment acceptance.
- The tested source checkpoint is 53f8f9e87a27c4fb064b4cae0e1aa5a7b8e9deb5; later documentation-only commits should not be mistaken for source changes or silently assumed to have a new completed CI run.


### v2.9.2 startup repair
Three-component versions accepted by source installer; all seven batch entrypoints retain failure exit codes and pause on outer helper failure. Existing web/backend logic unchanged. Windows startup and fresh CI remain to be verified.


### 2026-12-14 — V2.9.2 Python 3.10 startup compatibility regression repair
- Historic source comparison: commit 53ed25d3a7 supported Python 3.10, but the 2.9.2 launcher and pyproject had advanced minimum to 3.11. Existing 3.10.10 venv stopped before dependency verification.
- Restored Python 3.10 in main BAT version checks, Find_Python310.ps1 candidate validation/search, pyproject metadata and thermoai/deployment.py preflight.
- Python 3.10 TOML parsing uses tomli; Pillow uses 12.x on 3.10 and 13.x on 3.11+; explicit packaging dependency added. Bumped runtime dependency marker to 7 to trigger compatible dependency refresh without deleting any existing venv or project data.
- Added Python 3.10 Ubuntu/Windows CI matrix jobs, retained 3.11/3.12 and added startup regression assertions. Full live Windows start and Python 3.10 CI acceptance must be confirmed from workflow results; code commits alone do not establish runtime success.
- Preserve application 2.9.2 version string, 41-class taxonomy, model/training data, permanent application folder and all existing features.

- Python 3.10 CI exposed an additional startup dependency regression: `filelock>=4.3,<5` excludes 3.10. Requirements now select `filelock>=3.32.7,<4` on 3.10 and `filelock>=4.3,<5` on 3.11+, and runtime marker advanced to 8. Confirmed by the Python 3.10 install failure log, not inferred from version syntax alone. Fresh post-fix CI still required.


### V2.9.3
Patch increment for Python 3.10 startup fixes and optional component CI coverage. Windows and GPU acceptance pending.


V2.9.3 startup hotfix: corrected dataset_builder version marker; isolated PyTorch hardware wheel installation from shared dependency resolution on PyPI. User Windows retest pending.


### Email integration phase 1
Opt-in TLS SMTP, environment-only credentials, fixed recipients, durable outbox, automatic completed inference GeoJSON, test/status/manual resend API. Pending: UI, OAuth/API providers, ambiguous sending-state recovery, failure notifications, integration tests and live SMTP acceptance.

Gmail-only integration: fixed TLS Gmail endpoint, app-password environment configuration, Settings panel, delivery history and explicit retry for ambiguous interrupted deliveries. Live Gmail acceptance pending.

## 2026-12-14 — user-requested cloud workflow and UI reconciliation (source checkpoint)
- Current baseline before changes: 7247b70 (Gmail outbox regression test). Existing same-host detached inference worker, durable SQLite queued claims, duplicate suppression, heartbeat, accelerator admission, job status/SSE, reviewed GeoJSON exports and VLM Review subtab were source-confirmed. docs/DETACHED_INFERENCE_DEPLOYMENT.md explicitly says cross-host authenticated worker/object-storage queue is **not implemented**; do not mark cloud remote deployment complete.
- UI: VLM Review is already in Detect & Review → VLM Review (index.html ~703 and ~808), with JS chat and approval-bound Co-Pilot actions. Added a direct AI provider settings navigation button (8722655).
- Email: current source supports opt-in Gmail SMTP only, common recipients, durable SQLite delivery history, retry/manual queue/test; does NOT support Microsoft 365 OAuth, arbitrary SMTP/API providers, CC/BCC, secure browser credential configuration or failed-inference alerting. Gmail source is docs/GMAIL_SETUP.md. Updated Settings UI to disclose provider limits and present server-supplied provider status (3d1444c); status endpoint supplies nonsecret provider name (0f41ba4).
- No claims of full application audit, full 15-item implementation, running UI browser tests or cloud/GPU acceptance. Connected review covered web Settings, VLM chat, system_integrations routes, email outbox, inference job runner auto-enqueue, worker ownership/heartbeats and existing deployment docs. Remaining scope: genuine cross-host auth/download/object storage/queue, automatic model selection, email provider expansion, worker/host-specific availability and Windows startup review; full feature-to-UI inventory and executed regression testing are pending.


## CUDA and email follow-up checkpoint — 2026-12-14

Implemented on main: CUDA-only selective torch repair (ed92997), training installer NMS validation (f93ca69), localization validation (e7c2ffb), launcher CUDA validation (9893ed1), GeoJSON completeness (f458b56), SMTP shutdown duplicate prevention (acb87d5), attachment tests (b79320a), delivery claim fencing (7c05c74).
Windows GPU acceptance and regression execution remain outstanding. Do not automatically download CPU torch or reinstall healthy CUDA packages.
Open: pre-training NMS, dependency integrity across all entrypoints, checkpoint recovery, encrypted email settings and Save/Test UI, OAuth consent setup, crash notification reconciliation, remote monitoring, cross-host dispatch/download, model selection, GPU recovery, temporary cleanup, Windows startup and MCP mutex, dedicated VLM settings, UI wiring and full connected audit.


## Remaining implementation register — 2026-12-14 (latest checkpoint)

| Implementation | Status |
|---|---|
| CUDA-only dependency installation | Implemented; Windows acceptance pending |
| Selective dependency repair | Implemented; Windows acceptance pending |
| CUDA NMS installer and training preflight | Implemented; GPU acceptance pending |
| GeoJSON attachment completeness | Implemented; regression execution pending |
| SMTP duplicate-delivery prevention | Partial: ambiguous delivery requires manual reconciliation |
| Email delivery ownership validation | Implemented; regression added f1cde78, not executed |
| Gmail OAuth2 authentication | Partial: refresh-token flow only |
| Encrypted email credential storage | Pending |
| Email configuration UI | Pending |
| Worker crash notifications | Partial |
| External inference API | Partial |
| Persistent cloud job queue | Partial |
| Cross-host inference worker | Pending |
| Authenticated orthomosaic downloader | Pending |
| Automatic model selection | Pending verification |
| Remote inference monitoring | Partial |
| GPU resource management | Partial |
| Interrupted-job recovery | Partial |
| Temporary file cleanup | Partial |
| Windows worker automatic startup | Pending |
| Windows MCP installer mutex correction | Partial: all six component installers and launcher release lock before completion/error prompts; runtime ownership and orphan protection remain open |
| Dedicated VLM configuration | Deferred at user request; not complete |
| Unwired UI/UX controls | Pending audit |
| Regression tests | Partial; execution pending |
| Full manual line-by-line audit | Incomplete |
| Handover document | Updated at this checkpoint |

MCP compatibility checks and targeted repair: aa96bb7, dfab65e, cd3a8bf, 26c3561. Prompt lock release: 095872b, d243f78, 8455724, 8e0eac0, 1b1b3d2, 17636b8, 44caa3c. Preserve shared environment protection; do not allow pip mutation while the application is active. No Windows acceptance test was executed. Next functional priority: encrypted email configuration and worker crash reconciliation; VLM deferred.
