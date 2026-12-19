# On-screen implementation log — v2.1.10.70

This log is maintained in the repository and the key entries are also reported in the live conversation.

## 2026-12-13 — Detection runtime and Windows regression pass

### 1. Detection `project_id` UnboundLocalError
- **Observed:** `local variable 'project_id' referenced before assignment` during Detect & Review.
- **Root cause:** `InferenceJobRunner.run_detection_job` assigned `project_id` and `run_id` only inside the optional raw-image image-ZIP block, but the completion/evidence-compaction path uses `project_id` unconditionally. Orthomosaic-only jobs do not enter the ZIP block.
- **Fix:** added `_persisted_inference_job_identity`; load and validate project/run identity from the persisted inference job immediately after it is retrieved, before optional image-ZIP logic. The ZIP path now reuses the validated variables.
- **Regression coverage:** added valid orthomosaic/no-raw-image identity coverage and missing project/run/wrong-kind cases.
- **Commit:** `3e600bf57cbccb8ac57fbab7f414ba2b679a5ed2`.

### 2. Windows MCP integration-command assertion
- **Observed:** Windows test expected the pip cache path to be embedded in a `cmd.exe` command that actually invokes the dedicated MCP installer.
- **Root cause:** test encoded the non-Windows direct-pip command contract for the Windows installer path.
- **Fix:** assert the Windows command invokes `Install_MCP_Components.bat`; separately verify that the installer configures `%INSTALL_DIR%\\cache\\pip` and passes it to pip. Non-Windows still asserts `--cache-dir` in the direct command.

### 3. Windows raster-display cache invalidation
- **Observed:** test changed a small GeoTIFF in place, restored mtime and expected ctime/inode change. Windows does not guarantee that ctime behaves like POSIX change-time.
- **Fix:** include a BLAKE2b content fingerprint for small raster assets (up to 8 MiB) in the display-profile cache key. Large orthomosaics remain stat-keyed to avoid full-file hashing during map tile requests.
- **Regression coverage:** existing same-size/same-mtime content-change test now validates the new fingerprint path.

### 4. CUDA DataLoader worker test
- **Observed:** Windows expected 6 workers while the code intentionally caps CUDA auto-workers at 4 on Windows.
- **Fix:** split expectations by explicit platform; Linux check expects 6 from 12 CPUs, Windows check expects the documented 4-worker cap.

### Validation state
- Latest run before these changes: Linux Python 3.10/3.12, pinned YOLO26-OBB runtime and Ruff/mypy passed; Windows suite failed with the above 3 assertions. Security dependency audits found vulnerable locked/transitive versions and remain open. New CI is required to validate the current commits.

## 2026-12-13 — Audit B-01: hosted path containment (implementation 1/37)
- **Baseline:** e211854c50aef4cc5b32b833e9360cb01cc47dcc.
- **Issue:** Hosted API middleware trusted relative client-supplied paths beyond the special 'root' field, enabling traversal via route-dependent resolution.
- **Change:** Require absolute client filesystem paths in hosted mode; reject Windows drive or backslash-based path syntax where incompatible; use the existing `resolve_within_root` containment helper for canonical symlink-aware verification. Absolute paths outside `SOLARPV_DATA_ROOT` return 403. Remote http/https/s3/gs URLs retain existing behavior. Desktop mode is unchanged.
- **Modified:** `thermoai/api.py`.
- **Validation:** Static inspection only; per user policy no test suite execution before implementation 10 and no test suite edits before implementation 30.
- **Next:** Audit B-02 (verify source and existing remediation before coding).

## 2026-12-13 — Audit B-02 and B-03 baseline reconciliation
- **B-02:** Pre-existing fix verified in `thermoai/inference.py` (lines 742–793): reader handle cleanup is in the outer `finally` after the `ThreadPoolExecutor` context exits. Do **not** repeat this fix. The separate 0.5-second producer join cancellation behavior remains a review item.
- **B-03:** Pre-existing fix verified in `thermoai/defect_stitching.py`: `_can_stitch` computes major-axis lateral offset and rejects cross-track offsets above 0.35 of the minimum short side. Do **not** repeat.
- **No implementation increment** for pre-existing fixes; next unresolved audited defect is B-04.

## 2026-12-13 — B-04 reviewed image-ZIP refresh (new implementation 2)
- **Defect:** Browser-safe `get_job_summary` strips `image_zip_source_root` and `image_detection_assets`, so refresh always rejects with HTTP 409 and status updates can destructively replace full job results.
- **Fix:** Added `SQLiteStore.get_raw_job_result` selecting only internal job metadata and result JSON, without detection-table hydration or browser sanitization. Switched all four reviewed-ZIP internal job reads to the raw accessor; existing API summary remains sanitized.
- **Files:** `thermoai/store.py`, `thermoai/api.py`.
- **Checks:** Static code inspection, no test suite edits or executions under the 10/30 policy.
- **Next:** B-05 incomplete model-detection rehydration after manual missed issue.

## 2026-12-13 — B-05 retain model detections after manual missed issue (new implementation 3)
- **Defect:** Adding one missed-issue box inserted a partial `assets[].detections` array into a compacted inference result; `get_job()` then suppressed the authoritative SQLite detection rehydration, hiding original model detections and GeoJSON exports.
- **Fix:** For compacted results keep `assets[].detections` absent, persist manual box in canonical detections table, and refresh `detection_count` using an SQL count scoped to run and asset. Preserve legacy non-compacted behavior.
- **File:** `thermoai/store.py` plus implementation log and handover.
- **Checks:** Static inspection only; tests not modified or executed per policy.
- **Next:** B-06 scale/offset GeoTIFF display consistency.

## B-06 — Raster display scaling
- Apply existing per-band scale/offset helper before RGB conversion in API preview, XYZ tiles and annotation overview; retain raw palette indices and nearest-neighbor palette preview resampling.
- Static inspection only; runtime tests deferred to scheduled checkpoint.

## B-07 — Hard-negative crops and review UI
- Use persisted pixel polygons directly for georeferenced crops; validate raster crop bounds before reads.
- Add selected excluded model detection export button to Detect & Review, using the active run technology and existing endpoint; report export path or failure. No automatic training registration.
- Static review only; scheduled tests unchanged.

## B-08 — Confidence filtering follow-up
- Existing unregistered-frame threshold filter verified; reject non-finite scores in remaining raw fallback and evidence archive paths.
- Static inspection only; tests deferred.

## B-09 — Boundary-safe four-corner OBB
- Existing four-corner normalization verified. If its rotated envelope extends outside the raster, use the clipped geometry's in-bounds axis-aligned envelope. Edge-only orientation tradeoff; static review, tests deferred.

## B-11 — Training device and metadata
- Pass resolved device to YOLO26OBBConfig (including checkpoint resume); preserve initial metadata in completed run metadata. Static review only.

## B-12 — Training resolution defaults
- Replace hardcoded 512×640 request defaults with optional dimensions; worker resolves omissions from GENERAL.TileProfile (width×height). Explicit dimensions retained. Static review only; inspect other schema consumers at scheduled validation.

## B-13 — Read-only inspector
- Opening datasets no longer invokes destructive cleanup. Existing invalid-label flags remain. Normalize high-bit-depth grayscale previews using shared contrast range. Explicit save behavior unchanged. Test milestone due.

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


## v2.1.10.70
Version rollover; no tests executed for this release.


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


### 2026-12-14 — B/F/H manual source and connected-component audit

**B-16 follow-up — annotated JPEG peak-memory admission:** added a pre-allocation working-set estimate using source dtype sizes, per-band validity masks, conversion intermediates, RGB output and Pillow canvas. Full-frame annotated JPEG export now rejects estimates above 512 MiB before embedded metadata reads or raster pixel reads. It does not resize images or alter OBB coordinates. Commits: [7200631](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/7200631cc02113700a8670adafac1acab6a41351) and conservative intermediate-buffer correction [a97c493](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/a97c493d76d0fc3aafbcbf43b0556b13549b0389). Static source review only; no runtime memory profiling or tiled JPEG implementation. BigTIFF GDAL metadata fallback still explicitly reports embedded camera metadata as unverified.

**F-02 follow-up — calibration/POS sidecar upload:** hosted chunked uploads now accept CSV, TXT, XML and XMP sidecars, enforce a 64 MiB limit, reject empty/non-UTF-8/NUL-containing text, and expose those extensions in the hosted file picker. Existing TIFF/JPEG/PNG/GeoJSON/ONNX validation and TIFF-only COG conversion remain unchanged. Commits: [8e2212d](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/8e2212d56f4df6eb89b3575fb1fd5621b331ee2f), NUL-byte validation correction [85c6497](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/85c6497fd919896539e806617c842141ce8dc527), and picker update [34a1019](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/34a1019b7bf4dcc73cdfcc9a5587185ad92135b5). Raw-folder browser upload/grouping remains unimplemented; operators can still select a folder already present under the hosted data root. Sidecar semantic parsing remains in the existing calibration adapters. No tests run or edited.

**Connected-component and regression review:** re-read defect_stitching.py, obb.py, inference tile-reader lifecycle, raster preview routes, detection mutation routes, Co-Pilot attachment routes, negative-sample routes, chunk-upload start/status/chunk/complete/cleanup paths, retention deletion guards, SSE polling and hosted JSON middleware. Confirmed component-wide cross-track validation and unique-source-tile checks remain present; no duplicate review mutation route was introduced by the recent router extraction. B-02 reader contexts remain owned and closed by the producer only after its ThreadPoolExecutor exits; the 0.5-second consumer join is a bounded wait, not a parent-side GDAL handle close. No additional safe source correction was justified in these inspected paths. Static inspection only; the full FastAPI route table, ASGI body replay/disconnect behavior, Windows locking, GDAL cancellation and Docker runtime have not been executed.

**H-series acceptance:** H-01 through H-05 source paths and connected callers rechecked. Upload staging/spool/complete share one filesystem; bounded spool writes, fsync/atomic promotion, session lock reference counting and TTL cleanup are present. cgroup quota-aware ONNX thread defaults, bounded/replayed JSON middleware, Linux-aware deployment preflight, non-root Docker image, named /data volume, and managed artifact retention guards remain in place. H-01–H-05 are not marked runtime-accepted: Windows/POSIX locking, ASGI disconnect/replay, Linux cgroup variants, Docker build/startup/volume writes and concurrent retention still require platform execution. No tests run or edited.

**Checkpoint:** implementation counter advances from 6/50 to 8/50 (B-16 and F-02 follow-up items). Existing tests and test suite remain untouched. Next: continue B/F/H manual connected-consumer reconciliation, close any further verified source defects, and persist exact remaining runtime acceptance blockers. M-01/M-02 remain excluded by user direction; canonical 41-class taxonomy and thermal preprocessing defaults are unchanged.


### 2026-12-14 — F-series connected-consumer regression fixes

**F-02 fresh hosted-session picker regression:** found that choosePath() selected the hosted picker only when a token was already cached. A first-time hosted browser therefore attempted the desktop tkinter /api/v1/browse route after authentication, which hosted mode intentionally rejects. The picker now probes /api/v1/hosted/files through fetchWithHostedAuth(); a fresh hosted session prompts and retries before opening the root-confined hosted picker, while desktop mode falls back only on the explicit 'Hosted picker is unavailable' response. Commit [927e40b](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/927e40bdb41f6db16cdc35d22f55e12afeb62e3e).

**F-04 Detect & Review OBB rotation:** added source-pixel ±5° rotation controls for selected model OBBs, rejects rotations outside the original image bounds, marks edits dirty and reuses the existing persistence endpoint. Manual missed-issue drawings are not modified by these controls. Commit [a89a400](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/a89a4009e9d023edac1103a7410e591a480f1876). No test or browser runtime executed.

**F-06 malformed polygon regression:** the review canvas now validates each polygon before drawing, only creates OBB handles for exactly four corners, safely skips malformed geometry, and guards selection/initial zoom when bounds cannot be computed. The visible-page snapshot also preserves malformed entries as empty geometry instead of throwing while mapping polygon coordinates. Commits [9d40e74](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/9d40e74e8a924dec0c8e7c1b9bdd80a0c34592ea), [8875a06](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/8875a068a0736d2a390cbe04dfab725f43cfcdf6) and [e745553](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/e745553572349f297ee75cd3735fbc31ce04d4eb). No tests or browser runtime executed.

**Checkpoint:** implementation count advances from 8/50 to 11/50. Test suite remains untouched and tests remain deferred until 50. F-02 raw-folder upload/grouping is still open; the hosted server-side folder picker remains available for data already on the server. B/F/H platform acceptance remains separate from static source fixes.


**F-05 Co-Pilot detection orchestration:** approval of a start_detection action now switches to Detect & Review, attaches to durable job events on desktop, falls back to authenticated status polling for hosted mode/disconnected streams, and reopens the completed result through the existing historical-run workflow. Failed/cancelled/interrupted terminal states are surfaced without discarding the current review. Commit [8563c3e](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/8563c3edeb420997bdf35dc6f7663910df4723ae). No browser runtime or tests executed. Testing checkpoint advances from 11/50 to 12/50.


F-05 connected-control follow-up: while Co-Pilot inference is being monitored, the active job ID is now assigned to the Detect & Review cancellation control; cancellation is enabled during monitoring and the control is reset on terminal completion. This keeps cancellation attached to the same persisted job rather than only attaching read-only progress. Commit [4079551](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/4079551ee423b0f793cf66af254862a3b8d0b6f1). No browser runtime or tests executed; implementation count remains 12/50.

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


## 2026-12-14 — v2.1.10.71 security, Windows cleanup, and CI source-archive fixes
- Fixed Windows ASGI harness application logging handle lifetime: temporary process-specific handlers are closed before Windows removes test application data (59c55ae).
- Updated package requirements to patched Pillow 13+, filelock 4.3+ and PyTorch 2.14.1, with minimum Python 3.11; PyTorch official CPU/cu126/cu130 indexes are retained and unavailable cu128 selection removed.
- Windows launch and training/localization/ONNX/MCP/vector installers now use 2.1.10.71 and PyTorch 2.14.1 checks, with a bumped runtime-install marker and Python discovery requiring 3.11+. Existing data/model directories are unchanged; existing Python 3.10 private venvs require manual replacement rather than destructive automatic migration.
- Security and CI workflows use Python 3.11+, with package artifact SolarPV_v2.1.10.71.zip contingent on required test, Docker and quality jobs. Pending: verify actual latest CI results, installer/DirectML availability, BigTIFF metadata and complete Section 7 source audit. No suppressed or bypassed security results.


### v2.1.10.71 — Section 7 targeted reduction and connected-component checks
Removed four proven unwired settings schema entries (DETECTION.TileOverlap, UseCache, SaveDetectionInput; PATHS.ReviewExportFolder) with schema regression assertions. Kept active GENERAL.TileOverlapPct, TRAINING.TrainDevice and other non-dead functionality. Manually compared current source with stale PDF claims: worker_host is real, ONNX output name cache remains consumed, retention cleanup remains reachable and TrainDevice overrides Device. Avoided destructive removal. Fixed duplicate Python 3.11 discovery entries. Pending migration-dependent Section 7 changes and full source-by-source audit remain recorded in AUDIT_HANDOVER.md, not hidden or bypassed. New full CI/security acceptance required.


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

### 2026-12-14 — Section 7 backup/restore duplication cleanup
- Commit [4ed9f1e](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/4ed9f1e06de5bdb4de057ad1224d5c818739ac55) removes the second, unused managed-file enumeration in `thermoai/backup.py`. The restore path now builds `managed_paths` once from the configured files, optional VLM pattern-memory database and manifest-backed inference evidence, with the main `store.path` retained as the database target. Inspected validation, pre-restore snapshot, rollback and replacement consumers; all still use `managed_paths`.
- **Manual/local verification:** the touched file compiled successfully; `tests/test_backup_restore.py` and `tests/test_managed_retention.py` passed locally (**13 passed**). Tests were executed but not edited. No migration, database format, external storage, taxonomy or other roadmap changes.
- **Open Section 7:** consolidation of genuinely separate database ledgers only with a safe migration and backup/restore compatibility plan; Co-Pilot production gating; API and frontend code deduplication verified against callers; complete connected-component and desktop/hosted runtime acceptance. Credential-storage redesign remains user-excluded (P12). Do not mark Section 7 complete.

### 2026-12-14 — v2.1.10.72 incremental Section 7 Make Data optimization
- Commit 0dca5868b4d4269292ed65c8b78cab6c5c7c49ca reduces PNG pre-promotion validation from two Image.open calls to one per image, keeping size, format and integrity checks.
- Reviewed connected Make Data staging and file-generation logic, tiling and dataset indexing. No runtime tests run for this change; broader efficiency and release acceptance remain open.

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


### 2026-12-14 — v2.1.10.73 Make Data workflow integration (interim, source-level audit)
- Starting source revision cb2518776e1a29d72afbe8c164dba611eba79f1a (v2.1.10.72). Added native-CRS preserving asynchronous single/folder Make Data with cooperative generation/preflight/staged-validation cancellation, phase progress, persistent job result, and new browser progress/cancel controls. Existing synchronous desktop API remains.
- Connected components: thermoai/dataset_jobs.py, thermoai/dataset_control.py, thermoai/routes/dataset_build.py, thermoai/dataset_builder.py, thermoai/api.py, thermoai/store.py, thermoai/job_lifecycle.py, thermoai/web/index.html; no new competing tile/model pipeline.
- MCP tools solarpv_start_make_data, solarpv_start_batch_make_data, and solarpv_train_from_make_data_job use explicit user elicitation and existing API/service contracts; Co-Pilot stages the same actions for approval. Added POST /api/v1/dataset/jobs/{job_id}/train, reusing the existing training entry point only after a fully completed dataset and path verification. No auto-training without approval.
- Manual source-review corrections: avoid eager raster import on API startup (6b04afa, 9776c3d, b6568c1); atomic cross-process dataset job reservation (dbb82b0, 00967d0); PID-identity recovery (05139ef, d9fc245); hosted derived-output confinement (a1bde26, f7f899a); Windows reparse-point discovery guards (595889f); API Make Data request imports (42147df); safe failure on worker bootstrap (d6ffa16); cancellation during discovery/staged validation (e8ed5a7); correct persisted job status URL (8fec6eb); preserve partial batch outcomes (95738f5); reject linked cancellation marker (2f316e5).
- Release version set to 2.1.10.73 in package metadata and core module. This is interim, NOT an assertion of complete workflow implementation or full acceptance.
- Open: full approval-controlled multi-stage autonomous orchestration including training-to-detection, review edits and metric-triggered recommendations; idempotent retry/reconciliation; distributed/remote workers; browser refresh resume; Windows/POSIX/Docker/ASGI and representative site/hardware acceptance. In-process daemon dataset workers cannot resume after crashing; stale jobs are marked interrupted. Cancellation of a batch cannot roll back already-published site outputs. Test suite untouched and not executed this pass; manual review is not runtime acceptance.
- Preserve 41-class taxonomy, all protected masks, independent native per-ortho CRS, thermal defaults, loss algorithms, live metrics/CSV, GeoJSON and desktop compatibility. M-01/M-02, P12/P13 and Supabase excluded. Do not certify release ZIP solely because GitHub can produce a source snapshot.

- Follow-up source review commits 0ad61f3, 8f4478e and ba8d68e: clarified cancellation-file cleanup ownership, confirmed independent GeoJSON input CRS vs orthomosaic native output CRS, and rejected mismatched single/folder job request types. No runtime tests or certified archive claim.

### 2026-12-14 — R4/R5 connected component audit
- 8741cf2a3bf74b9a6588f5c5f2902586f83bb905: narrow orphan-partial cleanup to managed UUID names with absent staging session; unique exclusive manifest temporary path with finally cleanup. Locks, quotas and chunk hash behavior unchanged.
- dbfe5d18020c0648d2511cc67d863f6d6860212c: preserve OBB provenance, aliases, view/consensus/class fields while mapping tile-local polygons into parent coordinates.
- Inspected chunked_uploads.py startup/cleanup/spool/manifest/completion, inference.py tile mapper and run_asset, tiling.py and obb.py. Re-read committed files and verified expected changes. Full repo runtime tests, actual concurrent uploads, Windows ACL and rotated geospatial reference runs not performed. R1/R2/R4/R5/R6 remain source-open; R3 source closed. No test changes or manual CI; no release ZIP.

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


### 2026-12-14 — Python 3.10 startup regression fix (V2.9.2)
- **Root cause:** launcher Python>=3.11 check rejected preexisting Python 3.10.10 environment; package metadata and preflight also required >=3.11. Further Python 3.10 blockers: `tomllib` missing from stdlib and Pillow>=13 not published for Python 3.10.
- **Fixed:** reenable 3.10 environment reuse and interpreter discovery; per-interpreter Pillow 12/13 requirements, tomli parser fallback, direct packaging dependency; preflight accepts >=3.10; runtime dependency marker increment 6 -> 7.
- **Verification:** added Python 3.10 CI on Windows and Ubuntu and startup compatibility regression assertions. Recheck workflow statuses; full Windows 3.10 clean installation and browser startup are not yet claimed until actually run.
- **Preserved:** version 2.9.2, validated permanent source/data paths, existing venv, models/runs/taxonomy, Python 3.11/3.12 support, hosted Linux behavior.

- Python 3.10 CI exposed an additional startup dependency regression: `filelock>=4.3,<5` excludes 3.10. Requirements now select `filelock>=3.32.7,<4` on 3.10 and `filelock>=4.3,<5` on 3.11+, and runtime marker advanced to 8. Confirmed by the Python 3.10 install failure log, not inferred from version syntax alone. Fresh post-fix CI still required.

## 2026-12-19 — v2.9.63 audit follow-up on release/v2.9.63-webapp-audit

[Component changes, test evidence, outstanding failures and Carbon instructions](SolarPV_Webapp_Audit_and_Carbon_Handover.md)

- Fixed metrics and stage rollups, Label Inspector, OpenAPI, replay inputs, state serialization, raster coverage, batch error reporting, worker heartbeat and strict-negative mask grouping. Warmup patch a20b956.
- Full Linux suite before warmup change: 710 passed, 54 failed, 6 Windows skips. Subsequent focused run: 74 passed. No additional failing IDs compared with initial 95. No GitHub Actions run confirmed.
- Hold production approval. Reconcile each UI assertion, confirm unknown technology remapping, verify inference-only access and run Windows CUDA, live VLM and end-to-end delivery acceptance.
