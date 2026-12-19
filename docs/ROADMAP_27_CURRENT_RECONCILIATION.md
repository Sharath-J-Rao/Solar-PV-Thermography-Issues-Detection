# 27-item roadmap — reconciled against current main

Source baseline: legacy “Complete 27-Item Pending Roadmap Audit Matrix (v2.1.10.62 vs. v2.1.10.69.4)”. Current reconciliation date: 2026-12-14. The legacy PDF is an audit snapshot, **not** the current implementation authority. Source observations are distinguished from runtime acceptance.

Status: **S** scope-closed with explicit exclusions; **P** partially implemented / incomplete source or acceptance; **D** user-deferred; **A** runtime/hardware/reference-dataset acceptance only (not automatically a missing code feature). These are not pass/fail CI results.

| # | Status | Roadmap item | Current source evidence and remaining work |
|---|---|---|---|
| 1 | D | API modularization | Existing routes/services retained; remaining monolith extraction is user-deferred. Do not reactivate R1. |
| 2 | P | Independent workers | Detached inference polling, separate training/inference services and durable claims exist. Runtime health, independent crash/timeout acceptance remain. |
| 3 | P | Raster infrastructure | Thread-aware reader lifetime, per-band scaling, dynamic display profiles, native CRS and palette-aware renderers exist. Real GDAL/large-raster acceptance remains C15. M-02 excluded. |
| 4 | P | Hosted uploads | Browser grouped resumable chunk upload, SHA-256, bounded concurrency, quota/metadata validation exist. Interruption and multi-process hosted acceptance remain C15. |
| 5 | P | Geospatial/tile correctness | Tile masks, edge guards, OBB stitching and class-aware NMS exist. Reference-site and rotated-boundary acceptance remain C15. |
| 6 | P | Filesystem security | Hosted data root enforced across previews, XYZ coordinate and tile endpoints (5087a78, fad2cca); path-jail helpers exist. Tenant isolation is deferred. |
| 7 | P | Regression baseline | Tests exist; new raster-coordinate and hosted-preview confinement tests (35d3cfc, 4571c4b). CI and real browser acceptance require successful latest-head run. |
| 8 | D | Multi-service Docker | CPU/GPU/independent-inference worker Compose profiles exist; distributed multi-host queue/broker is outside current single-host scope. |
| 9 | D | Hosted identity/RBAC | Single hosted bearer-token mode remains supported; OIDC, RBAC and tenants intentionally out of scope. |
| 10 | D | S3/GCS object storage | Cloud object storage abstraction, credential integration and cross-host transfer intentionally out of scope. |
| 11 | S | Database-backed management | Job persistence, migrations, backup/restore exist. Additional history/retention refinements explicitly deferred by user. |
| 12 | S | Directory indexing | Recursive incremental index, metadata and status exist; remaining high-scale/index coordination refinements explicitly deferred. |
| 13 | S | Geo-NMS | Native affine ground-coordinate NMS and raw/ortho fusion implemented (71337c0, 62f9a3c, 27ff4bb); further camera-pose extensions/benchmarks not required. |
| 14 | P | Multi-view consensus | Registered raw-frame consensus and distinct-source provenance exist. Conflicts, occlusion and real-site accuracy cannot be certified without reference observations. |
| 15 | P | Hard-negative mining | Georeferenced export and review trigger exist; false-positive clustering and val/test leakage measurement need controlled datasets. |
| 16 | P | Thermal normalization | Asset-wide sampling and raster scale/offset use shared with preview and XYZ. Additional RGB/reflectance model-specific preprocessing remains out of scope. |
| 17 | A | Accuracy/GSD validation | GSD advisory and class technology rules present; true precision/recall site benchmark requires curated reference datasets. |
| 18 | P | Training/model pipeline | Independent training worker, controls, metadata and metrics exist; Windows/GPU pause-resume, VRAM and artifact lineage acceptance remain. |
| 19 | P | Detect & Review | Authenticated imagery, OBB editing, rotations, statuses, undo, filters, pagination and reviewed export exist. Browser data-loss/concurrency acceptance remains. |
| 20 | P | XYZ viewer | F01/B06/F03 source fixes pre-exist. Added native CRS/WGS84 click lookup, layer visibility, current-page review filter, bounded concurrent tile fetch/cache, modal safeguards (c5e091f, 014a4e3, abd7bd0, 44e77ee, a4043e2, 2603ba0). Browser acceptance pending. |
| 21 | P | Reporting | History selector and CSV/JSON/GeoJSON/ZIP exports exist; CSV spreadsheet formula guard improved (44e77ee). Executive report/cross-run analytics are separate optional additions. |
| 22 | A | Windows acceptance | Source launchers and compatibility work exist; real Windows install and runtime evidence needed. |
| 23 | A | CUDA/NVIDIA acceptance | CUDA/DirectML/ONNX provider options exist. Actual GPU drivers, VRAM and training-resume acceptance not certified. |
| 24 | A | Large-site stress | Bounded tile cache and hosted concurrency improvements exist. Gigapixel/large raw-folder stress remains a hardware/site acceptance exercise. |
| 25 | P | Production operations | Security CI, logging, health, backup/restore and Docker profiles exist. Disaster recovery, monitoring alerts and full fresh-head CI acceptance remain. |
| 26 | P | MCP Co-Pilot | Project/dataset/job/training/inference/review tools, confirmation and action logging exist. Recent approved validation comparison (f412f78); full tool/API parity and hosted runtime approval tests still open. |
| 27 | P | AI-controlled training | Dataset summaries, AI experiment plans, run comparisons, fingerprint/checksum validation and no-auto-deploy guard exist. Controlled retraining and hardware acceptance remain. |

## Changes made during this reconciliation

- **Hosted raster access:** require a regular file and enforce the configured hosted data root on preview, tile-info, coordinate and tile endpoints. Implementation: [5087a78](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/5087a7855e0de2f12252816f133bf287d826b82b), [fad2cca](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/fad2cca47a07354c7b3d67055baeb0a327720620), hardening [5f6cba9](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/5f6cba9499147cb294b93475abadeb83c950f432).
- **Native XYZ viewer:** inspect native CRS/WGS84 coordinates by click; layer visibility and local filter control; avoid modal-opening and drag-cancellation races; zoom out to large-raster extents; cap concurrent tile fetches to 12, dynamic decoded image cache 128–256 tiles; prevent status/help overlap. Source: c5e091f, 014a4e3, abd7bd0, 44e77ee, a4043e2, 2603ba0.
- **Co-Pilot monitor identity:** keep the existing review's job identity until the newly monitored inference result is successfully reopened; use a distinct monitoring job for cancellation. Source: abd7bd0.
- **CSV export protection:** quote review CSV and prevent spreadsheet formula execution in untrusted string fields. Source: 44e77ee.
- **Regression additions:** [projected WGS84 coordinate and invalid-request checks](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/35d3cfceefa7670585affe1520d04e7817e647c2), [hosted preview confinement](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/4571c4b0c3910f0ea10dcb89040122c77c844ca5).

## Guardrails and acceptance

- Existing 41-class canonical taxonomy, protected training masks/losses, native CRS per orthomosaic, previous review data, and desktop/hosted single-host behavior must not be replaced.
- R1 modularization is deferred; R8–R10 multi-host/cloud/tenant integrations are deferred; extra R11/R12 improvements deferred; R13 limited to ground Geo-NMS, other expansions not required. M-01 and M-02 explicitly excluded.
- Static browser script parse was checked after frontend edits. Full browser automation, ASGI/FastAPI route-table, real Windows/Linux CUDA, Docker and site benchmarking are **not** certified by these source commits. Record them under C15.
- CI for rapid push commits may be cancelled or pending; only a successful workflow on the final head can validate this snapshot. Do not equate a historical green workflow to current code.

### Hosted 401 refresh follow-up
- fe958c61df8081e30ebd449e9d142c9117258253: when an initial hosted request receives 401 with a cached token, invalidate only that attempted token before prompting so the cached token is not silently reused; parallel requests share the existing prompt.
- b7ba264b0b9d628587f01e3ff49d569463f9475e: a rejected retry clears only the token it used, preserving a newer concurrently refreshed token.
- Frontend JavaScript compiled with the function parser; isolated stale-token 401 retry was executed with a mocked fetch and verified the old token was removed before retry with the new token. Full browser and ASGI runtime acceptance remain C15.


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
