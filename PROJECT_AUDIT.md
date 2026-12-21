# PROJECT_AUDIT.md — HelioRise

## Release `2.9.67.88` (`cp0054`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.88_cp0054.zip`
- **Parent archive:** `HelioRise_v2.9.67.87_cp0053.zip`
- **Parent SHA-256:** `57178c22e00101e6ba86f8d581924337d73a060526f0248145720d75e548808e`
- **Status:** `CHECKPOINT` (verified: all Python files AST-valid, zero untimed `subprocess.run`, HR-49 TF32/cuDNN invariants preserved, unit-tested `HR-88-HEAD-PARITY` train `nms` propagation & legacy `one2many` checkpoint auto-alignment, consolidation BN unfreeze & ignore-mask warmup clamp, `eff_warmup=None` serialization, validator unknown-class filter audit, and root doc/manifest sync)
- **Completed IDs:** `HR-88-HEAD-PARITY, HR-88-CONSOLIDATION-BN, HR-88-CONSOLIDATION-WARMUP, HR-88-RESOLVED-CFG-NONE, HR-88-VAL-MASK-AUDIT`
- **Rollback:** Revert to `HelioRise_v2.9.67.87_cp0053.zip` (`57178c22e00101e6ba86f8d581924337d73a060526f0248145720d75e548808e`).
- **Exact next action:** Extract `HelioRise_v2.9.67.88_cp0054.zip`, verify live detections on existing `best.pt` (auto-aligned to `one2many+NMS`), and run fresh training with matched `one2one` validation and unfrozen consolidation BN stats.

---

## Release `2.9.67.87` (`cp0053`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.87_cp0053.zip`
- **Parent archive:** `HelioRise_v2.9.67.86_cp0052.zip`
- **Parent SHA-256:** `eb03ede24ee2483d34c184e127cb308d12cbd49f2e2051cb9a384ceee1e91f74`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes, `folder_supervision.py` HR-49 TF32/cuDNN invariant intact; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified `stage_technology_virtual_dataset()` Poly->Thin-Film staging + empty-stage guard, Fast Scan & Prepare v2 with verified zero-copy hardlink negative staging, overnight OOM/worker recovery detectors + early CUDA allocator setup + Windows awake guard, and 8/8 core preflight gates)
- **Completed IDs:** `HR-87-SEQ-POLY-THINFILM, HR-87-FAST-SCAN-PREPARE-V2, HR-87-OVERNIGHT-STABILITY`
- **Rollback:** Revert to `HelioRise_v2.9.67.86_cp0052.zip` (`eb03ede24ee2483d34c184e127cb308d12cbd49f2e2051cb9a384ceee1e91f74`).
- **Exact next action:** Extract `HelioRise_v2.9.67.87_cp0053.zip` once active training finishes, press `Ctrl+F5`, test fast Scan & Prepare, and configure **Poly first → Thin-Film → Consolidate** (e.g. `10` ep stages + `20` ep consolidation) for your next overnight run.

---

## Release `2.9.67.86` (`cp0052`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.86_cp0052.zip`
- **Parent archive:** `HelioRise_v2.9.67.85_cp0051.zip`
- **Parent SHA-256:** `7a429c9eebc95c39c305b3f968d765317c107019175b0e8b6af8304105d7a2e4`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified `start_server_batch_folder_job` skipping already-done same-issue sites + legacy pre-cp0052 path-tag sites, queueing changed-issue and brand-new sites, returning clean completed snapshot when all sites already done, forcing all sites when toggle OFF, and 8/8 core preflight gates)
- **Completed IDs:** `HR-86-BATCH-SKIP-DONE`
- **Rollback:** Revert to `HelioRise_v2.9.67.85_cp0051.zip` (`7a429c9eebc95c39c305b3f968d765317c107019175b0e8b6af8304105d7a2e4`).
- **Exact next action:** Extract `HelioRise_v2.9.67.86_cp0052.zip` once active training finishes, press `Ctrl+F5`, and re-run Batch Folder Detect on your parent folder — already-done sites with unchanged issues will skip automatically while new/changed sites run.

---

## Release `2.9.67.85` (`cp0051`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.85_cp0051.zip`
- **Parent archive:** `HelioRise_v2.9.67.84_cp0050.zip`
- **Parent SHA-256:** `123a96f6d09fb73cb2d67b36ef7083d0782f1130f8dc5938e563ed49f0f8be29`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified cross-run `record_reviewed_missed_issues_bulk` without PK collision, `validate_raster_mbtiles()` accepting PNG raster MBTiles & rejecting vector `.pbf` MBTiles, auto-inherited Master GeoJSON pairing with `.mbtiles` in Make Data & Batch Detect, and 8/8 core preflight gates)
- **Completed IDs:** `HR-85-MANUAL-ID-COLLISION, HR-85-RASTER-MBTILES`
- **Rollback:** Revert to `HelioRise_v2.9.67.84_cp0050.zip` (`123a96f6d09fb73cb2d67b36ef7083d0782f1130f8dc5938e563ed49f0f8be29`).
- **Exact next action:** Extract `HelioRise_v2.9.67.85_cp0051.zip` once active training finishes, press `Ctrl+F5`, and re-run Batch Detect / GeoJSON import (and optionally test raster `.mbtiles` sites).

---

## Release `2.9.67.84` (`cp0050`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.84_cp0050.zip`
- **Parent archive:** `HelioRise_v2.9.67.83_cp0049.zip`
- **Parent SHA-256:** `ce27a694658ea9834e2240f81e98aa6730583e994d5f28fd004bc5f56f027907`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified loopback-only MCP auto-approve off/scoped/full + remote block, saved folder auto-fallback with zero raw path leaks, cp0049 MCP training flags, and 8/8 core preflight gates)
- **Completed IDs:** `HR-84-MCP-AUTO-APPROVE, HR-84-MCP-SAVED-FOLDERS, HR-84-MCP-TRAIN-SPEED-FLAGS, HR-84-MCP-UI-AUTOCONFIG`
- **Rollback:** Revert to `HelioRise_v2.9.67.83_cp0049.zip` (`ce27a694658ea9834e2240f81e98aa6730583e994d5f28fd004bc5f56f027907`).
- **Exact next action:** Extract `HelioRise_v2.9.67.84_cp0050.zip` once active training finishes, open **AI Advisor → MCP**, pick **Auto-approve train & detect (scoped)**, click **Auto-configure local hosts**, and reconnect Antigravity.

---

## Release `2.9.67.83` (`cp0049`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.83_cp0049.zip`
- **Parent archive:** `HelioRise_v2.9.67.82_cp0048.zip`
- **Parent SHA-256:** `2a80f7381c98f1036a48414f9c4a07b90f650cdfc357cdc6544b70cf68206cc6`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes, `folder_supervision.py` HR-49 TF32/cuDNN invariant intact; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified exact `<1e-12` numerical LR & momentum parity between `PerBatchOneCycleController` and PyTorch `2.2.2` `torch.optim.lr_scheduler.OneCycleLR`, epoch-shim non-overwrite, over-step clamp, resume fast-forward, and 8/8 core preflight gates)
- **Completed IDs:** `HR-83-ONECYCLE-LR, HR-83-ZERO-RISK-GPU-OPTIM`
- **Rollback:** Revert to `HelioRise_v2.9.67.82_cp0048.zip` (`2a80f7381c98f1036a48414f9c4a07b90f650cdfc357cdc6544b70cf68206cc6`).
- **Exact next action:** After the active training run finishes, extract `HelioRise_v2.9.67.83_cp0049.zip` on WS14, press `Ctrl+F5`, and use **OneCycleLR (per-batch super-convergence)** on fresh 60–80 epoch runs (keeping it OFF for gentle sequential fine-tunes).

---

## Release `2.9.67.82` (`cp0048`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.82_cp0048.zip`
- **Parent archive:** `HelioRise_v2.9.67.81_cp0047.zip`
- **Parent SHA-256:** `fabe410e25f130995340b4a222af5dec604e07fffd84bbc0168c409d09c73688`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes, `folder_supervision.py` HR-49 TF32/cuDNN invariant intact; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified hosted-safe idle VRAM unload in `serve()` & `poll_persisted_jobs()`, `should_validate_epoch()` schedule, `ValPeriod`/`cuda_fast_kernels` schema & defaults, and 8/8 core preflight gates)
- **Completed IDs:** `HR-82-DETECTOR-VRAM-RELEASE, HR-82-OPTIONAL-VAL-PERIOD, HR-82-OPTIN-CUDA-FAST-KERNELS`
- **Rollback:** Revert to `HelioRise_v2.9.67.81_cp0047.zip` (`fabe410e25f130995340b4a222af5dec604e07fffd84bbc0168c409d09c73688`).
- **Exact next action:** Let the current WS14 training run complete, then extract `HelioRise_v2.9.67.82_cp0048.zip`, press `Ctrl+F5`, and verify automatic pre-training detector VRAM release plus the optional `Validate every N epochs` and `Fast CUDA kernels` controls in **Train → Setup & Run**.

---

## Release `2.9.67.81` (`cp0047`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.81_cp0047.zip`
- **Parent archive:** `HelioRise_v2.9.67.80_cp0046.zip`
- **Parent SHA-256:** `1c30131c18b088c143fab53c9e72a3739905738f302ebc8837b9b6c7b46a0a56`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; fast PNG/JPEG O(1) scan + truncation rejection + 300-file speed benchmark; untrained-class resolution E2E; 8/8 core preflight gates passed)
- **Completed IDs:** `HR-81-REVIEW-ASPECT-SYNC, HR-81-ZERO-MISSING-CSS, HR-81-FAST-SCAN-PREPARE, HR-81-UNTRAINED-CLASS-GUARD`
- **Rollback:** Revert to `HelioRise_v2.9.67.80_cp0046.zip` (`1c30131c18b088c143fab53c9e72a3739905738f302ebc8837b9b6c7b46a0a56`).
- **Exact next action:** Let any active `cp0046` training run finish first, then extract `HelioRise_v2.9.67.81_cp0047.zip` on WS14, press `Ctrl+F5`, and verify fast Scan & Prepare, crisp unstretched PV tables in Review, styled Classwise modals, and clean detections with zero untrained-class noise.

---

## Release `2.9.67.80` (`cp0046`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.80_cp0046.zip`
- **Parent archive:** `HelioRise_v2.9.67.79_cp0045.zip`
- **Parent SHA-256:** `1cfca3179aa5b572807da33972664f29091fc6a23fee46460b5199f0c4a87de3`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken relative imports, 260 unique routes, 121 JSX components 0 undefined + E2E tests for Classwise Store/Batch/History/Feedback, Training & Detection Run Compare, `app_version` recording, and 8/8 core preflight gates passed)
- **Completed IDs:** `HR-80-CLASSWISE-STORE, HR-80-CLASSWISE-BATCH-API, HR-80-CLASSWISE-HISTORY-API, HR-80-CLASSWISE-FEEDBACK-API, HR-80-CLASSWISE-UI, HR-80-RUN-COMPARE, HR-80-RUN-APP-VERSION, HR-80-ZERO-SILENT-EXCEPT`
- **Rollback:** Revert to `HelioRise_v2.9.67.79_cp0045.zip` (`1cfca3179aa5b572807da33972664f29091fc6a23fee46460b5199f0c4a87de3`).
- **Exact next action:** Extract `HelioRise_v2.9.67.80_cp0046.zip` on WS14, press `Ctrl+F5`, and test the Classwise-First views, Training & Detection Run Comparison, and `v2.9.67.80` badges on new runs.

---

## Release `2.9.67.79` (`cp0045`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.79_cp0045.zip`
- **Parent archive:** `HelioRise_v2.9.67.78_cp0044.zip`
- **Parent SHA-256:** `23d6510a6581790b5bd1e8daa9d10f508c58170627082717d6074fc12df0488f`
- **Status:** `CHECKPOINT` (sandbox verified: NCC warn-default + strict opt-in + hull preference/fallback + OOM single Pass-2 split + RawBatchSize=16 FP32 cap + Option 3 SAHI bounds clamp + 126-file AST/symtable/undefined-name scan + 8/8 core preflight gates passed)
- **Completed IDs:** `HR-79-OPT2-NCC-WARN, HR-79-OPT2-HULL-FALLBACK, HR-79-OPT3-SAHI-CLAMP, HR-79-RAW-OOM-CORE, HR-79-OPT23-RAW-BATCH-16`
- **Rollback:** Revert to `HelioRise_v2.9.67.78_cp0044.zip` (`23d6510a6581790b5bd1e8daa9d10f508c58170627082717d6074fc12df0488f`).
- **Exact next action:** Extract `HelioRise_v2.9.67.79_cp0045.zip` on WS14, press `Ctrl+F5`, and validate Option 2 (`orthomosaic_with_raw_fallback`) and Option 3 (`standalone_thermal_batch`) runs alongside Option 1.

---

## Release `2.9.67.78` (`cp0044`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.78_cp0044.zip`
- **Parent archive:** `HelioRise_v2.9.67.77_cp0043.zip`
- **Parent SHA-256:** `ed3f319de0b3873cc871971cc2ba78afd518526cfd05333c451274655e98f609`
- **Status:** `CHECKPOINT` (sandbox verified: FP32 CUDA predict parity + opt-in FP16 test + border-stitching/coalescing `[0..W, 0..H]` clamp tests + non-fatal export branch check + 126-file AST/symtable/undefined-name scan + 8/8 core preflight gates passed)
- **Completed IDs:** `HR-78-FP32-INFER-PARITY, HR-78-STITCH-BOUNDS-CLAMP, HR-78-NONFATAL-ZIP-EXPORT`
- **Rollback:** Revert to `HelioRise_v2.9.67.77_cp0043.zip` (`ed3f319de0b3873cc871971cc2ba78afd518526cfd05333c451274655e98f609`).
- **Exact next action:** Extract `HelioRise_v2.9.67.78_cp0044.zip` on WS14, press `Ctrl+F5`, and re-run the same orthomosaic at `conf = 0.25` to verify clean FP32 predictions without garbage classes or border `ExportError`.

---

## Release `2.9.67.77` (`cp0043`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.77_cp0043.zip`
- **Parent archive:** `HelioRise_v2.9.67.76_cp0042.zip`
- **Parent SHA-256:** `d4fd0df074108012ca6372e4cf053daeffb37ee33a939db3f455b8bb63761b16`
- **Status:** `CHECKPOINT` (sandbox verified: 0 undefined Python names across 126 files + 0 broken relative imports + 0 undefined JSX components across 121 components + RBAC hardening + CLAHE enhancement runtime check + feedback sites summary + 8/8 core preflight gates passed)
- **Completed IDs:** `HR-77-01-SHUTIL-IMPORT-FIX, HR-77-02-THERMAL-CONTRAST-IMPORT-FIX, HR-77-03-VACUUM-CACHE-FLUSH-FIX, HR-77-04-TRAINING-SNAPSHOT-SYNC-FIX, HR-77-05-BATCH-EMPTY-GEOJSON-FIX, HR-77-06-RBAC-ADMIN-HARDENING, HR-77-07-PROJ-DATUM-GRID-ACCURACY, HR-77-08-FEEDBACK-PER-SITE-UI`
- **Rollback:** Revert to `HelioRise_v2.9.67.76_cp0042.zip` (`d4fd0df074108012ca6372e4cf053daeffb37ee33a939db3f455b8bb63761b16`).
- **Exact next action:** Extract `HelioRise_v2.9.67.77_cp0043.zip` on WS14, press `Ctrl+F5`, and confirm **Train → Reviewed Feedback (1×/2×)** shows the new **Harvested Orthomosaic Sites** bar, **Settings → Email & Backup** Vacuum flushes cleanly, and Master GeoJSON batch runs complete without 0-feature or `shutil` errors.

---

## Release `2.9.67.76` (`cp0042`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.76_cp0042.zip`
- **Parent archive:** `HelioRise_v2.9.67.75_cp0041.zip`
- **Parent SHA-256:** `4024abeb8d6df5784c9d3fac849a3c0c2ea755446d8ad963d9303abc13844631`
- **Status:** `CHECKPOINT` (sandbox verified: real SQLite & VLM DB freelist/WAL `VACUUM` reclamation + `GET /storage` & `POST /vacuum` route execution + active-job `409` guard + admin RBAC + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-76-STORAGE-SQLITE-VACUUM-UI`
- **Rollback:** Revert to `HelioRise_v2.9.67.75_cp0041.zip` (`4024abeb8d6df5784c9d3fac849a3c0c2ea755446d8ad963d9303abc13844631`).
- **Exact next action:** Extract `HelioRise_v2.9.67.76_cp0042.zip` on WS14, press `Ctrl+F5`, open **Settings → Email & Backup**, and click **Storage & SQLite Vacuum Cleanup** whenever no training/detection job is running.

---

## Release `2.9.67.75` (`cp0041`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.75_cp0041.zip`
- **Parent archive:** `HelioRise_v2.9.67.74_cp0040.zip`
- **Parent SHA-256:** `37fde3a35d89519ca03b65b97b2b08f0342543a475802c46a18f3ac7ce2e621b`
- **Status:** `CHECKPOINT` (sandbox verified: UI aspect-ratio alignment & SVG `preserveAspectRatio='none'` markers + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-75-REVIEW-VECTOR-ASPECT-ALIGN`
- **Rollback:** Revert to `HelioRise_v2.9.67.74_cp0040.zip` (`37fde3a35d89519ca03b65b97b2b08f0342543a475802c46a18f3ac7ce2e621b`).
- **Exact next action:** Extract `HelioRise_v2.9.67.75_cp0041.zip` on WS14, press `Ctrl+F5`, open the same wide orthomosaic in **Review**, and confirm the cyan dashed boxes align cleanly to the top and bottom edges of every solar table at both 100% and zoomed-in native XYZ tiles.

---

## Release `2.9.67.74` (`cp0040`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.74_cp0040.zip`
- **Parent archive:** `HelioRise_v2.9.67.73_cp0039.zip`
- **Parent SHA-256:** `da11bdfc6b55663b21b50195e1c5f887e8574532b695cf79426f9db1af13a735`
- **Status:** `CHECKPOINT` (sandbox verified: Master GeoJSON STRtree clip return fix + 124-file AST/symtable + 8 core preflight gates passed; `has_geo_deps=False`)
- **Completed IDs:** `HR-74-MASTER-GEOJSON-CLIP-RETURN-FIX`
- **Rollback:** Revert to `HelioRise_v2.9.67.73_cp0039.zip` (`da11bdfc6b55663b21b50195e1c5f887e8574532b695cf79426f9db1af13a735`).
- **Exact next action:** Extract `HelioRise_v2.9.67.74_cp0040.zip` on WS14, press `Ctrl+F5`, and re-run Batch Folder detection with the Master GeoJSON option enabled to confirm every site completes `[geojson_compare]` cleanly.

---

## Release `2.9.67.73` (`cp0039`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.73_cp0039.zip`
- **Parent archive:** `HelioRise_v2.9.67.72_cp0038.zip`
- **Parent SHA-256:** `44b98f63cc0f9b66b3d5e0029a69b0bc36c0a6445d866b729319011470c6500d`
- **Status:** `CHECKPOINT` (sandbox verified: fresh DB + legacy DB `run_datasets` CHECK rebuild + FK check + `SCHEMA_VERSION == 13` + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-73-TP-LINEAGE-ROLE-FIX`
- **Rollback:** Revert to `HelioRise_v2.9.67.72_cp0038.zip` (`44b98f63cc0f9b66b3d5e0029a69b0bc36c0a6445d866b729319011470c6500d`).
- **Exact next action:** Extract `HelioRise_v2.9.67.73_cp0039.zip` on WS14, press `Ctrl+F5`; your already-trained weights from `Run_A-3-5-2_20261221_112302_438329` are already saved on disk under `<APP_HOME>\models\Run_A-3-5-2_20261221_112302_438329_best.pt`, and future training runs with Confirmed Positives (`1.0×`) will commit cleanly as `completed`.

---

## Release `2.9.67.72` (`cp0038`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.72_cp0038.zip`
- **Parent archive:** `HelioRise_v2.9.67.71_cp0037.zip`
- **Parent SHA-256:** `7b7fe2e612e68b2d804e99a69d9624cbb87e54b1736f0854a82502807014ce9f`
- **Status:** `CHECKPOINT` (sandbox verified: PyTorch FP32 & `.half()` Attention forward tests + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-72-ATTN-HALF-DTYPE-FIX`
- **Rollback:** Revert to `HelioRise_v2.9.67.71_cp0037.zip` (`7b7fe2e612e68b2d804e99a69d9624cbb87e54b1736f0854a82502807014ce9f`).
- **Exact next action:** Extract `HelioRise_v2.9.67.72_cp0038.zip` on WS14, press `Ctrl+F5`, and re-run sequential training with `AMP=True` to confirm Stage 1 validation & Stage 2+ handoff complete cleanly.

---

## Release `2.9.67.71` (`cp0037`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.71_cp0037.zip`
- **Parent archive:** `HelioRise_v2.9.67.70_cp0036.zip`
- **Parent SHA-256:** `c1f8fd463747ae546e3bbc6e0efcde4c210796d66c9a088426c6858c5ec189ac`
- **Parity baseline audited:** `SolarPV_v2_9_59.zip` (unmodified)
- **Status:** `CHECKPOINT` (sandbox verified: 124-file AST/symtable, E2E class-only 2.0x negative export + `validate_manifest_payload`, 8/8 core preflight gates)
- **Completed IDs:** `HR-71-CLASS-ONLY-2X-NEG, HR-71-UI-PARITY-V59, HR-71-TRAIN-AMP-NO-SYNC, HR-71-MAKEDATA-NO-FULL-READ`
- **Rollback:** Revert to `HelioRise_v2.9.67.70_cp0036.zip` (`c1f8fd463747ae546e3bbc6e0efcde4c210796d66c9a088426c6858c5ec189ac`).
- **Exact next action:** Extract `HelioRise_v2.9.67.71_cp0037.zip` on WS14, press `Ctrl+F5`, test **`2× Neg`** in Review, verify **Refresh/Download Images ZIP** in Review → Exports, **Show all 41** in Focus classes, and benchmark Make Data & AMP Training speed.

---

## Release `2.9.67.70` (`cp0036`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.70_cp0036.zip`
- **Parent archive:** `HelioRise_v2.9.67.69_cp0035.zip`
- **Parent SHA-256:** `a7cf160f10b0994b0599c17d446df42155b4660a7db834a67440e4b4de79a5b8`
- **Status:** `CHECKPOINT` (sandbox verified; 10,000-detection `bulk_review_detections` in `1.480s`)
- **Completed IDs:** `HR-70-METRICS-DATA-CLASSES-ONLY, HR-70-SAVE-ALL-FAST-FULL-SEND, HR-70-BULK-REVIEW-SQL, HR-70-REVIEW-SITE-RESET, HR-70-BULK-SET, HR-70-FAST-POLL`
- **Rollback:** Revert to `HelioRise_v2.9.67.69_cp0035.zip` (`a7cf160f10b0994b0599c17d446df42155b4660a7db834a67440e4b4de79a5b8`).
- **Exact next action:** Extract `HelioRise_v2.9.67.70_cp0036.zip` on WS14, press `Ctrl+F5`, check Metrics shows only data classes, and verify Save All + Bulk Confirm/Reject complete immediately without freezing.

---

## Release `2.9.67.69` (`cp0035`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.69_cp0035.zip`
- **Parent archive:** `HelioRise_v2.9.67.68_cp0034.zip`
- **Parent SHA-256:** `62c36df5005bd69b3921a6321fe43b7c1cba460eeb053f812ec8416f44cdb0c3`
- **Status:** `CHECKPOINT` (sandbox verified; `node --check`=False)
- **Completed IDs:** `HR-69-FOCUS-CLASSES-GEOJSON, HR-69-REVIEW-SITE-LABEL, HR-69-CLEAR-QUEUE-PERSIST`
- **Rollback:** Revert to `HelioRise_v2.9.67.68_cp0034.zip` (`62c36df5005bd69b3921a6321fe43b7c1cba460eeb053f812ec8416f44cdb0c3`).
- **Exact next action:** Extract `HelioRise_v2.9.67.69_cp0035.zip` on WS14, press `Ctrl+F5`, click **Clear Queue** once, verify the stale 22-site batch stays gone, verify Review displays the actual site name, and click **Scan Dataset** in **Train** to confirm **Focus classes** lists only your data GeoJSON classes.

---

## Release `2.9.67.68` (`cp0034`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.68_cp0034.zip`
- **Parent archive:** `HelioRise_v2.9.67.67_cp0033.zip`
- **Parent SHA-256:** `1b9443acb8e9daba07107c47f2bd87f2afab5146f05dd1291f7ad087dbbbf87c`
- **Status:** `CHECKPOINT` (sandbox verified; 17,000-detection bulk clear verified in `0.100s`)
- **Completed IDs:** `HR-68-BULK-CLEAR-FIX`
- **Summary of changes & rationale:**
  1. **`HR-68-BULK-CLEAR-FIX`:** Both `POST /api/v1/detect/{job_id}/clear-all` (`thermoai/routes/detection_actions.py:775`) and `import_missed_issues_from_geojson(replace_existing=True)` (`thermoai/missed_geojson_import.py:610`) iterated over every cleared detection ID calling `delete_reviewed_missed_issue()` and `remove_confirmed_positive_feedback_for_detection()` one by one—causing ~250,000 SQLite opens/commits on a 17,000-detection run and freezing both Clear All and Import GeoJSON. Replaced both loops with `delete_reviewed_exports_bulk()` and `remove_confirmed_positive_feedback_bulk()` in `thermoai/annotation.py`.
- **Rollback:** Revert to `HelioRise_v2.9.67.67_cp0033.zip` (`1b9443acb8e9daba07107c47f2bd87f2afab5146f05dd1291f7ad087dbbbf87c`).
- **Exact next action:** Extract `HelioRise_v2.9.67.68_cp0034.zip` on WS14, press `Ctrl+F5`, click **Clear All** and **Import GeoJSON** on the active run to confirm instant completion.

---

## Release `2.9.67.67` (`cp0033`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.67_cp0033.zip`
- **Parent archive:** `HelioRise_v2.9.67.66_cp0032.zip`
- **Parent SHA-256:** `8f487a79da3206a790bed9aded6876e445e67ab52964a1dbe9bdd96771722ab8`
- **Status:** `CHECKPOINT` (sandbox verified; WS14 live `[geojson_compare]` benchmark pending)
- **Completed IDs:** `HR-67-SQLITE-PURGE, HR-67-DIAG-STRTREE`
- **Summary of changes & rationale:**
  1. **`HR-67-SQLITE-PURGE` (`thermoai/annotation.py`):** Eliminated per-site full-directory JSON manifest scanning in `purge_reviewed_exports_for_asset()` by persisting indexed `asset_path_norm` and `issues_sha256` columns in `review_export_index` (with idempotent `ALTER TABLE` + one-time legacy backfill). Verified **0 `export_manifest.json` reads** during purge while preserving issue-hash isolation. Also indexed `tp-geo-*` lookup in `remove_confirmed_positive_feedback_for_detection()`.
  2. **`HR-67-DIAG-STRTREE` (`thermoai/missed_diagnostics.py`, `thermoai/missed_geojson_import.py`):** Added `STRtree` spatial indexing for `model_det_entries` in `diagnose_missed_issue()` (prebuilt once in `_shared_diag_ctx` and lazily built if omitted), reducing per-missed-issue overlap checks from $O(N)$ to $O(\log N)$ (100 missed issues × 2,000 model detections verified in `0.301s` with 100/100 exact overlap hits).
- **Rollback:** Revert to `HelioRise_v2.9.67.66_cp0032.zip` (`8f487a79da3206a790bed9aded6876e445e67ab52964a1dbe9bdd96771722ab8`).
- **Exact next action:** Extract `HelioRise_v2.9.67.67_cp0033.zip` on WS14, press `Ctrl+F5`, and re-run `11.tif` to confirm faster `[geojson_compare]` alongside the `cp0032` throughput profile.

---

## Release `2.9.67.66` (`cp0032`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.66_cp0032.zip`
- **Parent archive:** `HelioRise_v2.9.67.65_cp0031.zip`
- **Parent SHA-256:** `06936b9404a90e3a3c600bac41cc1ee1a96c2bc9ba39d2a92c1c2db72c54571a`
- **Baseline audited:** `HelioRise_v2.9.67.48_cp0014.zip` (unmodified)
- **Detailed audit report:** `docs/BATCH_PERF_AUDIT_cp0014_vs_cp0031.md`
- **Status:** `CHECKPOINT` (syntax, imports, targeted quicktests, backup compatibility & 8 preflight gates passed; WS14 RTX 4090 + rasterio live benchmark pending)
- **Completed IDs:** `HR-66-AUDIT-CP14-VS-CP31, HR-66-ADAPTIVE-PEAK-RAM-OFF-DEFAULT, HR-66-TILE-BATCH-24-RTX4090, HR-66-PERSISTENT-POST-POOL, HR-66-RADIOMETRY-STRTREE, HR-66-STRTREE-GRID-FALLBACK, HR-66-PASS2-SPECKLE-CAP, HR-66-STAGE-PROGRESS-10S-HEARTBEAT, HR-66-INDEXED-BULK-CLEANUP-V13COMPAT, HR-66-NO-UNCONDITIONAL-GC`
- **Rollback:** Revert to `HelioRise_v2.9.67.65_cp0031.zip` (`06936b9404a90e3a3c600bac41cc1ee1a96c2bc9ba39d2a92c1c2db72c54571a`).
- **Exact next action:** Extract `HelioRise_v2.9.67.66_cp0032.zip` on WS14, press `Ctrl+F5`, and benchmark full-site `11.tif` with `HybridInMemoryLoader=False`, `TileBatchSize=24`, persistent worker pool, `10s` stage telemetry heartbeat, and `STRtree` radiometry/merging.

---

## Release `2.9.67.65` (`cp0031`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.65_cp0031.zip`
- **Parent archive:** `HelioRise_v2.9.67.64_cp0030.zip`
- **Parent SHA-256:** `116de939498ce01bc6638cac883f984f7c48acb34d58284d330cbd60fef8e1f8`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live CUDA verification pending)
- **Completed IDs:** `HR-65-POST-TILE-HANG-FIX, HR-65-FAST-CANCEL, HR-65-VAL-SPEEDUP-AND-CLEANUP, HR-65-ISSUE-DUP-VALIDITY`
- **Summary of changes & rationale:**
  1. **`HR-65-POST-TILE-HANG-FIX` (Fixes `image_d423da.png` 30–50 min post-tile hang at `Processed 231 of 231`):**
     - Root cause #1: `InferenceJobRunner._job_update()` throttled updates within `1.0s` without checking `"phase"` changes, silently dropping the `merging` log update milliseconds after tile `231/231`.
     - Root cause #2: `coalesce_collinear_linear_anomalies()` ran an unindexed $O(N^2)$ pairwise `pa.distance(pb)` loop across all linear fragments—at `conf=0.10`, thousands of fragments froze 1 CPU core for 30–50 minutes. Replaced with per-class `Shapely STRtree` spatial indexing (`<1.5s` on 1,500+ fragments).
     - Root cause #3: Normal single-orthomosaic Option 1 still ran synchronous 500-JPEG `create_orthomosaic_detection_zip()` without `eff_fast_batch` parity or `phase="export"` updates. Mirrored lightweight batch export (instant GeoJSON/KML/CSV + automatic full upgrade on download) onto single-ortho runs and capped worker-pool `GDAL_NUM_THREADS="2"`.
  2. **`HR-65-FAST-CANCEL` (Instant Stop/Cancel):** Propagated `cancel_check` through `coalesce_collinear_linear_anomalies`, `deduplicate_tile_detections`, `stitch_tile_spanning_detections`, `geospatial_nms`, and `create_orthomosaic_detection_zip`, drained `batch_queue` before `producer.join(timeout=15.0)`, and added an inline **Stop** button beside `Running inference…` in **Detect → Run Setup**.
  3. **`HR-65-VAL-SPEEDUP-AND-CLEANUP` (Training Validation Speedup & Strictly Post-Use Cleanup):** Vectorized `FolderMaskOBBValidator.update_metrics()` (1 device transfer per batch + fast-path skip) and raised Windows val worker cap to `min(2, orig)`. Moved `cleanup_virtual_dataset_cache()` strictly AFTER `create_training_run_bundle_zip()`, `persist_training_dataset_lineage()`, and `store.update_job(..., status="completed")`, and ensured RAM/GC/CUDA cleanup in both inference and training runs strictly after every consumer finishes.
  4. **`HR-65-ISSUE-DUP-VALIDITY` (Issue-Keyed Duplication Validity):** Added `compute_geojson_issues_sha256()` and scoped `purge_reviewed_exports_for_asset()`, `remove_confirmed_positive_feedback_for_detection()`, `_purge_auto_hard_negatives_for_asset()`, `export_batch_site()`, and `supersede_prior_batch_runs_for_asset()` by `issues_sha256` so identical ortho/site names with different issues are preserved rather than overwritten.
- **Rollback:** Revert to `HelioRise_v2.9.67.64_cp0030.zip` (`116de939498ce01bc6638cac883f984f7c48acb34d58284d330cbd60fef8e1f8`).
- **Exact next action:** Extract `HelioRise_v2.9.67.65_cp0031.zip` on WS14, press `Ctrl+F5`, re-run the `conf=0.10` 231-tile orthomosaic to verify `merging -> deduplicating -> export -> completed` finishes rapidly without hanging and responds immediately to **Stop**.

---

## Release `2.9.67.64` (`cp0030`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.64_cp0030.zip`
- **Parent archive:** `HelioRise_v2.9.67.63_cp0029.zip`
- **Parent SHA-256:** `9e6f37febc9e8245234aceb1b5ebef0f73abe0351a4550a2e9058d1a8cae569f`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live CUDA sub-minute site benchmark pending)
- **Completed IDs:** `HR-64-HYBRID-RAM-LOADER, HR-64-PARALLEL-TILE-POST, HR-64-QUANTIZE-HALF, HR-64-STRTREE-GEONMS, HR-64-FAST-BATCH-EXPORT`
- **Summary of changes & rationale:**
  1. **`HR-64-HYBRID-RAM-LOADER` (Optional Single-Read RAM Loader + 1-Site Cache — Options 1 & 2):** Added configurable `HybridInMemoryLoader` (default `True`, `2048 MB` / `25%` free-RAM ceiling) with UI toggles in **Module & SAHI**, **Batch Folder**, and **Settings -> Detection**. Normal site orthomosaics decode once sequentially into RAM and serve inference tiles, feedback tiles, diagnostic windows, and overview thumbnails with zero repeated GDAL strip decompression, falling back automatically to `_fast_gdal_env` Rasterio windowed reads on oversized mosaics or when toggled off.
  2. **`HR-64-PARALLEL-TILE-POST` & `HR-64-QUANTIZE-HALF` (Options 1, 2 & 3):** Moved per-tile and per-raw-frame OpenCV box splitting and Hybrid Pass-2 recovery off the single-threaded GPU loop onto bounded CPU worker pools, auto-scaled untouched `RawLoadWorkers` for Option 2 & 3 raw batches, and resolved Ultralytics `quantize` dynamically to eliminate `'half' is deprecated` log spam.
  3. **`HR-64-STRTREE-GEONMS` & `HR-64-FAST-BATCH-EXPORT` (Post-Tile Merging & Export):** Indexed `geospatial_nms()` with `Shapely STRtree` + cached polygons ($O(N \log N)$ vs $O(N^2)$) and added optional `FastBatchLightweightZip` so batch sites write GeoJSON/KML/CSV immediately and upgrade 500 crop/strip JPEGs on demand when downloaded.
- **Rollback:** Revert to `HelioRise_v2.9.67.63_cp0029.zip` (`9e6f37febc9e8245234aceb1b5ebef0f73abe0351a4550a2e9058d1a8cae569f`).
- **Exact next action:** Extract `HelioRise_v2.9.67.64_cp0030.zip` on WS14, press `Ctrl+F5`, and run Option 1 / Option 2 / Option 3 or Batch Folder to verify sub-minute per-site detection throughput and zero `'half' is deprecated` warnings.

---

## Release `2.9.67.63` (`cp0029`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.63_cp0029.zip`
- **Parent archive:** `HelioRise_v2.9.67.62_cp0028.zip`
- **Parent SHA-256:** `4e5338cf41239624d273342de169e18d6cde5939659421abbe5e71154406eda9`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live 100-site CUDA throughput verification pending)
- **Completed IDs:** `HR-63-BATCH-PERF-READER, HR-63-BATCH-PERF-BULK-SQLITE, HR-63-BATCH-PERF-MASTER-STRTREE, HR-63-BATCH-PERF-TILE-CONTRAST, HR-63-RUNS-SCROLL-LIVE-TOP`
- **Summary of changes & rationale:**
  1. **Per-Site Batch Throughput Acceleration (`HR-63-BATCH-PERF-*`):** Eliminated six compounding I/O and CPU bottlenecks that made batch runs take many minutes per site across 100-site campaigns:
     - Single shared open GDAL/PIL window reader across all 250 `crops/` + 250 `issue_images/` `512x512` strips in `create_orthomosaic_detection_zip()` (`compresslevel=1`), reducing ~750 `rasterio.open()` IFD parses per site to 1.
     - Single shared open window reader, precomputed tile/detection geometry, and batched diagnostic log flushing across `diagnose_missed_issue()`.
     - Bulk SQLite transactions (`record_reviewed_missed_issues_bulk` and `retire_detections_bulk`), collapsing 500–1,200 separate SQLite `COMMIT`s and `result_json` rewrites per site into 2–3 commits.
     - In-memory `STRtree` spatial index cache in `_filter_geojson_to_raster_bounds()` so a plant-wide Master GeoJSON is parsed and CRS-projected once across all 100 sites rather than 100 times, plus skipping redundant synchronous `estimate_raster_gsd()` opens during 100-site HTTP enqueue when `training_gsd` is unset.
     - Parallel per-tile `Wallis`/`CLAHE` execution across the 4-worker reader pool *after* NoData skipping (instead of a blocking single-threaded 120M-pixel whole-raster pre-pass), integer fast-path in `_to_rgb_uint8()`, lossless `compress_level=1` on harvested feedback PNGs, and coalesced tile-progress SQLite updates.
  2. **Scrollable Detection Runs Table with Live & Queued Pinned Top (`HR-63-RUNS-SCROLL-LIVE-TOP`):** Wrapped the **Completed Detection Runs** table (`subTab === "history"`) in a `max-h-72 overflow-y-auto` scrollable container with a `sticky top-0 z-10` header, sorted `running` (live) and `queued` (FIFO) runs above finished historical runs with `2.5s` live polling and inline **Stop / Cancel** actions, ensuring **GPU Queue & Worker Logs** stays visible right below the table even when 100 site runs accumulate.
- **Rollback:** Revert to `HelioRise_v2.9.67.62_cp0028.zip` (`4e5338cf41239624d273342de169e18d6cde5939659421abbe5e71154406eda9`).
- **Exact next action:** Extract `HelioRise_v2.9.67.63_cp0029.zip` on WS14, press `Ctrl+F5`, and run your multi-site batch folder to verify per-site speed and the pinned live/queued scrollable **Runs & Queue** view.

---

## Release `2.9.67.62` (`cp0028`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.62_cp0028.zip`
- **Parent archive:** `HelioRise_v2.9.67.61_cp0027.zip`
- **Parent SHA-256:** `1aa231bbfcccd65e3506390419db3e5e8e891620227dba200ec0c6b02a313e22`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live browser & CUDA verification pending)
- **Completed IDs:** `HR-62-BATCH-QUEUE-CLEAR, HR-62-QUEUE-PERSIST-REFRESH, HR-62-QGIS-CANVAS-ZOOM, HR-62-MODAL-CSS-PARITY`
- **Summary of changes & rationale:**
  1. **`HR-62-BATCH-QUEUE-CLEAR` (Batch Process Queue Clearing):** Added `SQLiteStore.clear_queued_inference_jobs()` and `POST /api/v1/detect/batch-folder-job/clear-queue` so operators can cancel pending queued batch/inference jobs (and optionally stop active batch runs) and clear the batch queue window in one action, plus remove/cancel individual queued sites.
  2. **`HR-62-QUEUE-PERSIST-REFRESH` (Hard-Refresh Queue Window Persistence):** Persisted queue state (`det.batchSites`, `det.batchStatus`, `det.batchSkipped`, `det.queueWindowOpen`, `det.gpuQueueEntries`, `det.gpuQueueSummary`) via `localStorage` + string-safe `UIStateStore` updates (`"batchQueueCleared": "true"/"false"`), protected freshly scanned pre-run queues from being overwritten by older finished manifests on `Ctrl+F5`, and prevented cleared manifests from resurrecting after refresh.
  3. **`HR-62-QGIS-CANVAS-ZOOM` & `HR-62-MODAL-CSS-PARITY` (QGIS-Style Canvas Zooming & CSS Completeness):** Replaced center-only passive wheel zooming with exact cursor-anchored `computeQgisWheelZoom()` bound via non-passive `wheel` listeners across `ReviewPage`, `CanvasAnnotatorView`, `NativeTileModal`, `LabelInspectorView`, and `RawImageModal`. Added `Shift + Left-Drag` / **Zoom Box (`B`)** marquee zooming (`computeQgisBoxZoom`), Spacebar-hold pan, double-click cursor zoom, `+`/`-`/`0` extent keys, feature-framing **Zoom to Selection (`Z`)** / **Focus on Map**, and compiled `.h-[65vh]`, `.max-h-full`, and `.overscroll-none` CSS utility rules.
- **Rollback:** Revert to `HelioRise_v2.9.67.61_cp0027.zip` (`1aa231bbfcccd65e3506390419db3e5e8e891620227dba200ec0c6b02a313e22`).
- **Exact next action:** Extract `HelioRise_v2.9.67.62_cp0028.zip` on WS14, hard-refresh browser (`Ctrl+F5`), and verify batch queue persistence/clearing plus QGIS cursor-anchored wheel & marquee zooming on an orthomosaic.

---

## Release `2.9.67.61` (`cp0027`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.61_cp0027.zip`
- **Parent archive:** `HelioRise_v2.9.67.60_cp0026.zip`
- **Parent SHA-256:** `bd762699fcc527e2b8033b2f2d9c984a8a68c0a9fa00cfe36a376a2783ab34db`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live CUDA/rasterio runtime check pending)
- **Completed IDs:** `HR-61-LIVE-DETECT-BATCH-LOG, HR-61-OPT2-REG-IMPORT, HR-61-P1-NODATA-SIFT, HR-61-P1-STRUCTURAL-ANCHOR, HR-61-P1-YAW-FIRST, HR-61-P1-MULTIVIEW-HULL`
- **Summary of changes & rationale:**
  1. **`HR-61-LIVE-DETECT-BATCH-LOG` (Live Detection & Batch Process Log Window):** Operators previously had no live log window on **Run Setup** or **Batch Folder** (only a 1-line status bar and an admin-gated worker-log button hidden under **Runs & Queue**). Added `thermoai/live_process_log.py`, operator-accessible `GET /api/v1/detect/live-log` + `/api/v1/detect/live-log/download` routes (registered above `/api/v1/detect/{job_id}`), and full-width terminal log panels on both **Run Setup** and **Batch Folder** with 1.5s active polling, auto-scroll, pause/resume, source filters (`Combined`, `Events`, `Worker Console`, `Missed Diagnostics`), clear, collapse, and `.log` download.
  2. **`HR-61-OPT2-REG-IMPORT`:** Replaced broken registrar import in `missed_diagnostics.py` with `with OrthomosaicRegistrar(..., target_crs=ortho_crs) as registrar:`.
  3. **`HR-61-P1-NODATA-SIFT`, `HR-61-P1-STRUCTURAL-ANCHOR`, `HR-61-P1-YAW-FIRST`, `HR-61-P1-MULTIVIEW-HULL`:** Masked exterior nodata cutlines in SIFT, added independent Sobel-gradient structural NCC (`>= 0.18`) alongside explicit `reversibility_max_error_px` telemetry, tested yaw-aligned cardinal rotations ahead of `0°` on rotated passes, and gated multi-view projection on `support_polygon` + `absolute_anchor_verified`.
- **Rollback:** Revert to `HelioRise_v2.9.67.60_cp0026.zip` (`bd762699fcc527e2b8033b2f2d9c984a8a68c0a9fa00cfe36a376a2783ab34db`).
- **Exact next action:** Extract `HelioRise_v2.9.67.61_cp0027.zip` on WS14, hard-refresh browser (`Ctrl+F5`), verify live log streaming during a 2-site batch run and 1-epoch CUDA validation, or advance to `HR-P2`.

---

## Release `2.9.67.60` (`cp0026`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.60_cp0026.zip`
- **Parent archive:** `HelioRise_v2.9.67.59_cp0025.zip`
- **Parent SHA-256:** `e6971f5c783c3d217b6d9df06d4b037d54cc622adc6d284ec9dd43defcecb708`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 CUDA/rasterio runtime check pending)
- **Completed IDs:** `HR-60-E2E-VAL-TUPLE, HR-60-HTML-DETECT, HR-60-HTML-FEEDBACK, HR-60-HTML-STRIP, HR-60-TRAIN-CFG, HR-60-VRAM-BATCH, HR-60-RERUN-REPLACE, HR-60-SAME-CLS, HR-60-OPT2-WIRE, HR-60-EXPORT-WIN, HR-60-VLM`
- **Summary of changes & rationale:**
  1. **`HR-60-E2E-VAL-TUPLE` (Critical training validation crash):** `FolderMaskedE2ELoss.__call__` indexed `preds["one2many"]` directly, crashing with `TypeError: tuple indices must be integers or slices, not str` when Ultralytics `OBB` head ran in `model.eval()` mode during epoch/final validation and returned `(decoded_y, raw_branch_dict)`. Added tuple unwrapping matching `E2ELoss.__call__`.
  2. **`HR-60-HTML-DETECT`, `HR-60-HTML-FEEDBACK`, `HR-60-HTML-STRIP`:** Fixed unbound JSX helpers in `DetectPage` and `ReviewedFeedbackView`, and added `GET /api/v1/detect/{job_id}/detections/{detection_id}/issue-ortho-strip` for centered `512x512` Option 1 issue strips.
  3. **`HR-60-TRAIN-CFG` & `HR-60-VRAM-BATCH`:** Fixed premature `configured_seed` reference in `resolved_run_config.json` and added multi-tier VRAM batch scaling (`32`/`16`/`8`) for default `{8, 32}` batch sizes.
  4. **`HR-60-RERUN-REPLACE`, `HR-60-SAME-CLS`, `HR-60-OPT2-WIRE`, `HR-60-EXPORT-WIN`:** Replaced prior per-orthomosaic feedback pools, batch ZIPs, and finished SQLite batch jobs on re-run; enforced same-class mismatch guard on persistent queue workers; wired Option 2 raw-miss routing ledger; and switched Option 1 GeoTIFF strip rendering to bounded `512x512` window reads while keeping Option 2/3 raw frames unclipped.
  5. **`HR-60-VLM`:** Compensated centered Qwen-VL canvas margins in `bbox_2d` projections, preserved rotated module OBB tilt angles, hardened nested fenced-JSON parsing, and added Unsloth JSONL fallback + merged 16-bit checkpoint export.
- **Rollback:** Revert to `HelioRise_v2.9.67.59_cp0025.zip` (`e6971f5c783c3d217b6d9df06d4b037d54cc622adc6d284ec9dd43defcecb708`).
- **Exact next action:** Extract `HelioRise_v2.9.67.60_cp0026.zip` on Windows workstation WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, and run a 1-epoch YOLO26-OBB validation pass + 2-site batch re-run check.

---

## Release `2.9.67.59` (`cp0025`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.59_cp0025.zip`
- **Parent archive:** `HelioRise_v2.9.67.58_cp0024.zip`
- **Parent SHA-256:** `72c54ba839e8d606d8095479d186acfa413a4493b4cbec8b3fbc18a26956a4d1`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.58` (`cp0024`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.58_cp0024.zip`
- **Parent archive:** `HelioRise_v2.9.67.57_cp0023.zip`
- **Parent SHA-256:** `c9699050a4afe42265089db721eeb4854dc1f17bb51a0b0bc736b6012222c146`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.57` (`cp0023`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.57_cp0023.zip`
- **Parent archive:** `HelioRise_v2.9.67.56_cp0022.zip`
- **Parent SHA-256:** `51cbd2a3b3c44e845d1cb593df916e5f9bc1e1588b5d863e0f110a0662ebd08f`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.56` (`cp0022`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.56_cp0022.zip`
- **Parent archive:** `HelioRise_v2.9.67.54_cp0020.zip`
- **Parent SHA-256:** `7205d33eea4e7149917460759a94ebef0ac465d6e6556d17518b3461d99a3981`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.54` (`cp0020`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.54_cp0020.zip`
- **Parent archive:** `HelioRise_v2.9.67.53_cp0019.zip`
- **Parent SHA-256:** `be96119ae55c2eade57b0e9472fc803dce116b07cc1012f6da38cdd17a3bb361`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.53` (`cp0019`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.53_cp0019.zip`
- **Parent archive:** `HelioRise_v2.9.67.52_cp0018.zip`
- **Parent SHA-256:** `1ce5e37e06cfc2cbf41ffd342eccc0079e5c7438751fd596f1b31ac97b903315`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.52` (`cp0018`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.52_cp0018.zip`
- **Parent archive:** `HelioRise_v2.9.67.51_cp0017.zip`
- **Parent SHA-256:** `4a7ff0bcddf5425918888f66add29dd060419da0875415d802a5658680faadd0`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.51` (`cp0017`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.51_cp0017.zip`
- **Parent archive:** `HelioRise_v2.9.67.50_cp0016.zip`
- **Parent SHA-256:** `7522bc6d29689fa00308826d13232489dae6c61c79961c26fe2b1a8eb8c916f4`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.50` (`cp0016`) — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.50_cp0016.zip`
- **Parent archive:** `HelioRise_v2.9.67.49_cp0015.zip`
- **Parent SHA-256:** `cf03c401d4719ae4ce51b2f25d8002a15493f2b40a08e20d23003f5692556e79`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.49` (`cp0015`) — 2026-12-20 (Pre-BCE `torch.where` Masking, TF32/cuDNN Configuration Telemetry & Dual CPU+CUDA Preflight Math Oracle)

- **Delivered archive:** `HelioRise_v2.9.67.49_cp0015.zip`
- **Parent archive:** `HelioRise_v2.9.67.48_cp0014.zip`
- **Parent SHA-256:** `c9d6f97a1ca885a4e74f3a5e400f64bb17205e870a334edb2df848d2e5897fe9`
- **Desired outcome:** Cross-check TF32/cuDNN numerical configuration against `.59`, eliminate the shared `.59`/`.45`–`.48` post-BCE masking weakness (`raw = F.binary_cross_entropy_with_logits(...); return raw * mask`) where `NaN`/`±Inf` on ignored classes survived `0.0` multiplication, audit all six downgraded subsystems (pretrained-backbone loading, SE initialization on CUDA, Freeze BatchNorm, GradScaler skip handling, live telemetry throttling, and parallel dataset scanning), and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (`293` Python files AST/symtable/SQLite-timeout verified, pre-BCE `NaN`/`+Inf`/`-Inf` forward+backward isolation verified in PyTorch autograd, `130` passing sandbox checks)

### Engineering Records (`2.9.67.49` / `cp0015`)
- **`HR-49-PRE-BCE-MASK-01` (`thermoai/folder_supervision.py`, `thermoai/training_preflight.py`):** Masked `prediction` and `target` via `torch.where(active_bool, ..., zeros)` *before* `F.binary_cross_entropy_with_logits` and `torch.where(active_bool, raw, zeros)` *after* in `_MaskAwareBCE.__call__` (and pre-sanitized inactive logits before `sigmoid()` in `incomplete_label_ignore`).
- **`HR-49-TF32-CUDNN-AUDIT-01` (`thermoai/training_job_runner.py`, `thermoai/training_preflight.py`):** Recorded live `cuda_matmul_allow_tf32`, `cudnn_allow_tf32`, `cudnn_benchmark`, `cudnn_deterministic`, `weights_init_mode`, and `pretrained_backbone_path` into `run_metadata.json` and `preflight_receipt.json`.
- **`HR-49-CUDA-ORACLE-TELEMETRY-01` (`thermoai/training_preflight.py`, `thermoai/folder_supervision.py`, `thermoai/training_live_metrics.py`):** Added live CUDA AMP `SEChannelAttention` + `GradScaler` Inf-skip preflight verification when CUDA is available, added `found_inf_per_device` checking in `FolderMaskOBBTrainer.optimizer_step()`, and skipped `trainer.tloss` readback when `batch == 0` at epoch start.
- **Next action:** Extract `HelioRise_v2.9.67.49_cp0015.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast`** or **`IR · GPU Fresh Run`**, and run multi-epoch RTX 4090 training.

---

## Release `2.9.67.48` (`cp0014`) — 2026-12-20 (Pickle-Safe FP32 `Attention` `save_model()` Fix, Zero-D2H-Sync Loss, Restored Windows `file_system` Sharing, Full PNG `image.verify()` & Grayscale Mirror Replay Leak Prevention)

- **Delivered archive:** `HelioRise_v2.9.67.48_cp0014.zip`
- **Parent archive:** `HelioRise_v2.9.67.47_cp0013.zip`
- **Parent SHA-256:** `5012f3fc4eddf4c3074fca27844de9a4f3d31746baf3ddf46de24e21f0c4e531`
- **Desired outcome:** Fix the end-of-Epoch-1 `save_model()` crash (`Can't pickle local object '_wrap_attention_modules_fp32.<locals>._make_fp32_attn_fwd.<locals>._fp32_attn_fwd'`), eliminate all remaining per-batch CUDA-to-CPU synchronizations, restore `.59`'s Windows `file_system` sharing strategy and full Pillow PNG integrity verification, close the grayscale mirror omission in replay leak prevention, and harden NWD/ProbIoU/BCE/TF32 numerical parity.
- **Status:** `CHECKPOINT` (`292` Python files AST/symtable/SQLite-timeout verified, live `pickle.dumps` + `copy.deepcopy(model).half()` + `torch.save`/`torch.load` verified, truncated-PNG rejection verified, grayscale-mirror replay leak blocking verified, `125` passing sandbox checks)

### Engineering Records (`2.9.67.48` / `cp0014`)
- **`HR-48-ATTN-PICKLE-01` (`thermoai/folder_supervision.py`):** Replaced instance-level closure patching on `Attention.forward` with top-level `_heliorise_attention_fp32_forward` bound at the class level (`mod.__dict__` stays clean for `deepcopy` and `torch.save`).
- **`HR-48-ZERO-SYNC-WIN-FS-01` (`thermoai/folder_supervision.py`):** Validated supervision masks on CPU before `super().preprocess_batch()`, removed all `.cpu()` and `torch.isfinite` host-device syncs from `FolderMaskedOBBLoss.loss()` and AMP `optimizer_step()`, restored Windows `set_sharing_strategy("file_system")` + validation worker cap, and removed post-seed `allow_tf32` / `cudnn.benchmark` mutations.
- **`HR-48-PNG-VERIFY-01`, `HR-48-GRAY-REPLAY-LEAK-01` & `HR-48-NWD-LOSS-PARITY-01` (`thermoai/training.py`, `thermoai/training_job_runner.py`, `thermoai/web/index.html`):** Restored full Pillow `image.verify()` on PNG/JPEG/TIFF sources, added grayscale mirror discovery + `_gray` base-stem exclusion in replay leak prevention, clamped foreground OBB `w, h >= 1e-3` prior to `probiou`/`NWD`, kept `hsv_s = 0.0` in `thermal_aug`, and matched `.59` unchecked defaults for optional `nwdLoss`/`thermalAug`.
- **Next action:** Extract `HelioRise_v2.9.67.48_cp0014.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast`** or **`IR · GPU Fresh Run`**, and verify multi-epoch checkpoint saving (`last.pt` / `best.pt`) and convergence.

---

## Release `2.9.67.47` (`cp0013`) — 2026-12-20 (`v2.9.59`-Aligned OBB AMP Numerical Stability, Training Cancelled Popup Modal & AI Assistant Clear Conversation)

- **Delivered archive:** `HelioRise_v2.9.67.47_cp0013.zip`
- **Parent archive:** `HelioRise_v2.9.67.46_cp0012.zip`
- **Parent SHA-256:** `b47f373a5561a0281fbbc7e56082954c6da267eb05ead5c631ba1bee8ad36077`
- **Desired outcome:** Reconcile `v2.9.67.46` against the `SolarPV_v2_9_59.zip` reference baseline to restore `v2.9.59`'s numerical stability and per-batch speed under `AMP=True` (`~17s/epoch` on `1024x1024` tiles without Epoch-5 bias spikes or Epoch-7 `FP16 probiou` `NaN`), add a clear popup dialog when training is cancelled or stops, add `"Clear"` conversation buttons + backend SQLite clearing to the AI Assistant (both sidebar and workspace page), and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (all `291` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across `32.9k` lines of `index.html`, `0` PyTorch `UserWarning`s, and `121` passing sandbox gates)

### Engineering Records (`2.9.67.47` / `cp0013`)
- **`HR-47-FP32-OBB-LOSS-01` (`thermoai/folder_supervision.py`):** Wrapped `FolderMaskedOBBLoss.loss()` and `C2PSA` `Attention` in `_disable_amp_autocast()` + FP32 tensor promotion, skipped redundant CUDA `b_cls`/`b_idx` `.cpu()` syncs, guarded `loss_items` against single-batch `tloss` `NaN` latching, and added `FolderMaskOBBTrainer._repair_nonfinite_model_buffers()`.
- **`HR-47-V2959-OPT-AMP-01` (`thermoai/settings.py`, `thermoai/training_job_runner.py`, `thermoai/training_preflight.py`, `thermoai/training.py`):** Enabled `TRAINING.AMP = True` by default (CPU-safe via `effective_amp`), set GPU presets to `Warmup_Bias_LR = 0.0` and 41-class safe `AdamW` `LR0` (`0.0005` fresh / `0.0003` fine-tune) with automatic `warmup_bias_lr` & `close_mosaic` clamps, added `.detach()` at `training_preflight.py:86`, and deduplicated `replay_bank` OBB label lines.
- **`HR-47-AI-CLEAR-01` & `HR-47-UI-CANCEL-POPUP-01` (`thermoai/store.py`, `thermoai/ai_copilot.py`, `thermoai/api.py`, `thermoai/auth.py`, `thermoai/web/index.html`):** Added `POST /api/v1/train/ai/conversation/{conversation_id}/clear`, `rotateUuid()`, `"Clear"` conversation buttons in both `AiVlmSidebar` (`AI Advisor` & `VLM Review`) and `AdvisorPage` (`HelioRise Assistant`), `"Training Cancelled Safely"` / `"Training Failed"` popup modals in `TrainSetupView` & `MetricsView`, and a live `"Cancel Training"` button on the `MetricsView` banner.
- **Next action:** Extract `HelioRise_v2.9.67.47_cp0013.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`** (or **`IR · GPU Fresh Run`**) once to apply the updated preset values, and verify smooth RTX 4090 training.

---

## Release `2.9.67.46` (`cp0012`) — 2026-12-20 (Complete 18-Script Windows Launcher, EXE Builder & Docker Script Audit Closure)

- **Delivered archive:** `HelioRise_v2.9.67.46_cp0012.zip`
- **Parent archive:** `HelioRise_v2.9.67.45_cp0011.zip`
- **Parent SHA-256:** `42c68cf7933206eaaa473eeeda260bbb050c0fc71f1ea50359758bd86826c7d1`
- **Desired outcome:** Audit all 12 Windows `.bat` launchers/installers and all 6 `.ps1` helper scripts line-by-line (specifically checking paths with spaces, parentheses like `D:\Sharath(DONT DELETE)\...`, and apostrophes, plus all launcher regression tests across the 162-file test suite), resolve every defect found, and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (all 12 `.bat` and 6 `.ps1` scripts audited line-by-line, 0 unquoted path variables inside `cmd.exe` parenthesized blocks, 0 missing `goto` labels, `test_pip_consistency_and_vlm_isolation.py` `6/6` and `test_v2_9_57_2` `3/3` passing, and 455+ whole-suite sandbox unit/integration checks passing with 0 failures)

### Engineering Records (`2.9.67.46` / `cp0012`)
- **`HR-46-LNCH-01` (`Launch_Solar_PV_Thermography_Detection_App.bat`):** Removed redundant `pip install --no-deps` lines in `[Fast Upgrade]` that tripped `test_pip_consistency_and_vlm_isolation.py` (`assert "--no-deps" not in bat_txt`), ensured `%INSTALL_DIR%\logs` exists at `:fast_launch_server`, and replaced single-quoted `'%INSTALL_DIR%\logs\application.log'` in `:fail` with `$env:SOLARPV_HOME`.
- **`HR-46-LNCH-02` (`Build_Windows_EXE.bat`, `Install_Training_Components.bat`):** Quoted `"%BUILT_EXE%"` inside `if not exist "%BUILT_EXE%" (...)` so `cmd.exe` block parsing never breaks on paths containing `(` and `)` (such as `D:\Sharath(DONT DELETE)\...`), and passed `"%INSTALL_DIR%"` via `sys.argv[1]` in `Install_Training_Components.bat`.
- **`HR-46-LNCH-03` (`Update_Hosted_Docker.bat`, `Stop_Hosted_Docker.bat`, `thermoai/hybrid_pipeline.py`):** Added `docker info` liveness, `.env` existence, and active `docker-compose.multi.yml` stack detection to `Update_Hosted_Docker.bat` (plus `docker info` precheck in `Stop_Hosted_Docker.bat`), and documented `qwen-vl-utils>=0.0.14` in `train_vlm_lora.py` (`thermoai/hybrid_pipeline.py`).
- **Next action:** Extract `HelioRise_v2.9.67.46_cp0012.zip` on WS14 and run `Launch_Solar_PV_Thermography_Detection_App.bat` (`HR-WS14-BOOT`, `HR-P1..P4`).

---

## Release `2.9.67.45` (`cp0011`) — 2026-12-20 (Root Tracking Ledger Synchronization & `install_torch.py` Subprocess Timeout Closure)

- **Delivered archive:** `HelioRise_v2.9.67.45_cp0011.zip`
- **Parent archive:** `HelioRise_v2.9.67.44_cp0010.zip`
- **Parent SHA-256:** `2ed727f584d88c4c3f3e460b68193ca551be05afb73f6fc8f3bce06ca7f855e7`
- **Desired outcome:** Close the final housekeeping gaps identified on `cp0010`—add bounded `timeout` handling to the two root `pip install` `subprocess.run` calls in `install_torch.py` without breaking `test_installation_persistence_and_live_metrics.py`, synchronize all six root tracking documents (`PROJECT_STATE.json`, `CHANGELOG.md`, `PROJECT_AUDIT.md`, `PENDING_TASKS.md`, `REGRESSION_REGISTER.md`, `TEST_RESULTS.md`) to `v2.9.67.45` (`cp0011`), and lock both invariants with automated regression tests.
- **Status:** `CHECKPOINT` (all Python files AST/symtable/SQLite-timeout/duplicate-key verified, 0 non-test silent `except ...: pass` blocks, 0 `extractall` calls, 0 untimed `subprocess.run` calls across all non-test `.py` files including root entrypoints, 13-file `version_consistency` preflight passed, and all 6 root tracking records verified in sync; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field benchmarks remain pending on workstation hardware)

### Engineering Records (`2.9.67.45` / `cp0011`)
- **`HR-45-TORCH-TIMEOUT-01` (`install_torch.py`, `tests/test_installation_persistence_and_live_metrics.py`):** Added `SOLARPV_PIP_INSTALL_TIMEOUT_SECONDS` (default `3600s`, minimum `120s`) `timeout=pip_timeout` and `subprocess.TimeoutExpired` exit-code `124` handling to `install_torch.install()`, and updated `fake_run` in `tests/test_installation_persistence_and_live_metrics.py` to accept `**_kwargs`.
- **`HR-45-DOC-SYNC-01` (`PROJECT_STATE.json`, `CHANGELOG.md`, `PROJECT_AUDIT.md`, `PENDING_TASKS.md`, `REGRESSION_REGISTER.md`, `TEST_RESULTS.md`):** Recorded both `v2.9.67.44` (`cp0010`) and `v2.9.67.45` (`cp0011`) entries across all root audit/state ledgers and added automated version-sync assertions in `tests/test_v2_9_67_45_doc_sync_and_root_subprocess_timeouts.py`.
- **Next action:** Extract `HelioRise_v2.9.67.45_cp0011.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and execute RTX 4090 training (`HR-WS14-BOOT`, `HR-P1..P4`).

---

## Release `2.9.67.44` (`cp0010`) — 2026-12-20 (`Run_1` Epoch-9 `NaN` Weight-Poisoning Immunity, `ir_gpu` AMP Enablement & Section 20 Deep-Walkthrough Closure)

- **Delivered archive:** `HelioRise_v2.9.67.44_cp0010.zip`
- **Parent archive:** `HelioRise_v2.9.67.43_cp0009.zip`
- **Parent SHA-256:** `b83b95dd36832c105bb10de281385038044c48e4d316084c55111c8b8ed0e3da`
- **Summary:** Guarded `FolderMaskOBBTrainer.optimizer_step()` (`thermoai/folder_supervision.py`) against `clip_grad_norm_` `Inf -> NaN` weight/EMA corruption when `GradScaler` is disabled (`Run_1` Epoch 9 Batch 438) and sanitized `probiou` (`HR-44-TRN-NAN-01`); enabled `AMP=True` and `AutoWorkers=True` on `PRESETS["ir_gpu"]` and added a `Cache="disk"` `>=960px` warning (`HR-44-TRN-AMP-01`); replaced `zf.extractall` in `thermoai/vlm_trainer.py` with bounded ZipSlip/symlink-safe extraction, added `timeout=60` to `thermoai/runtime_acceptance.py` Docker cleanup, omitted `X-SolarPV-Saved-Path` in hosted mode, and hardened `HybridRAGStore` (`HR-44-SEC-ZIP-01`).

---

## Release `2.9.67.43` (`cp0009`) — 2026-12-20 (GPU Training Throughput Acceleration & Complete Software Audit Report Remediation)

- **Delivered archive:** `HelioRise_v2.9.67.43_cp0009.zip`
- **Parent archive:** `HelioRise_v2.9.67.42_cp0008.zip`
- **Parent SHA-256:** `565ff4988231a51244627a7a4f27e4e19e83d9475d077e1eea68103f868d072a`
- **Desired outcome:** Diagnose and resolve the GPU training throughput bottleneck alongside all findings in the *Complete Software Audit, Deep Code Inspection, Stress Testing & Regression Analysis Report* (`ISS-DEF-01..02`, `ISS-RUN-01`, `ISS-INT-01`, `ISS-PERF-01`, `ISS-SEC-01..05`, `ISS-REL-01`, `ISS-REG-01`, `ISS-POT-01..04`, `ISS-TEST-01`), verify all guards, and export a restorable checkpoint ZIP.
- **Status:** `CHECKPOINT` (all `287` Python files AST/symtable/SQLite-timeout/duplicate-key verified, **0** silent `except ...: pass` handlers across all non-test `.py` files, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `66` sandbox functional/PyTorch/security/lifecycle/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field benchmarks remain pending on workstation hardware)

### Training Slowdown Root-Cause & Fix (`TRN-SPEED-01..05`)
1. **108 Per-Batch `cudaStreamSynchronize` Host-Device Stalls Removed (`thermoai/folder_supervision.py`):** In PyTorch CUDA, every boolean mask index (`tensor[bool_mask]` and `tensor[bool_mask] = vals`) invokes `torch.nonzero(bool_mask)`, forcing a synchronous D2H copy that stalls the GPU stream. `_snapshot_inactive_rows`, `_restore_inactive_rows`, and `_restore_ema_rows` executed 96 boolean-mask operations per optimizer step across 48 parameter/optimizer/EMA tensors, while `FolderMaskedOBBLoss.loss`, `_MaskAwareBCE`, and `_NWDProbIoUBboxLoss` executed 12 more `bool(cuda_tensor)` syncs per batch. Replaced boolean indexing with a single CPU-derived 1D `int64` index tensor via asynchronous `index_select(0, idx)` / `index_copy_(0, idx, ...)` (plus an instant no-op short-circuit when all 41 classes are active), replaced `bool(torch.any(fg_mask))` with `weight.numel() > 0`, and moved loss invariant validation to CPU tensors before `non_blocking=True` H2D transfers.
2. **Windows DataLoader Starvation, `file_system` IPC & Pickle Bloat Fixed (`thermoai/training_job_runner.py`, `thermoai/folder_supervision.py`):** Raised the Windows `>=960px` auto-worker cap from `2` to `4` when `>=12 GiB` RAM is available (with a `4 GiB` queue budget), removed the `file_system` multiprocessing sharing override, enabled Ampere/Ada TensorCore `allow_tf32` + `cudnn.benchmark=True`, and cleared duplicate `supervision_manifest` / `image_groups` dictionaries after `FolderMaskYOLODataset` initialization to shrink Windows `spawn` worker pickling.

### Complete Software Audit Report Remediation Matrix (`2.9.67.43` / `cp0009`)
- **`ISS-DEF-01` (`PASS`):** `Install_ONNX_CUDA_Components.bat` & `Install_ONNX_DirectML_Components.bat` `:ort_rollback` detect `ORT_RESTORED_EXTRA` (`inference`, `cuda`, or `directml`) from `providers.txt` before `--heal`.
- **`ISS-DEF-02` (`PASS`):** Added `SQLiteStore.cancel_queued_job()` and wired `JobLifecycleService.cancel()` to cancel unclaimed queued `training`, `dataset`, and `inference` jobs immediately (releasing the accelerator slot); aligned `_JOB_ID_RE` to `1..128` chars in `worker_control.py` and `api.py`.
- **`ISS-RUN-01` (`PASS`):** `run_api.py` handles `PORT=""` cleanly, fails fast before socket/thread creation if `uvicorn` is missing, and sends an allowed `Host` header from `SOLARPV_ALLOWED_HOSTS` in `_open_browser_after_health()`.
- **`ISS-INT-01` (`PASS`):** Unified `docker-compose.multi.yml` (`solarpv` service with `api` network alias, required `SOLARPV_API_TOKEN:?`, and `SOLARPV_TRAINING_DISPATCH_MODE: external` supported in `thermoai/api.py`), `deploy/Caddyfile`, `Dockerfile` (`--extra-index-url https://pypi.org/simple`), and `Stop_Hosted_Docker.bat`.
- **`ISS-PERF-01` (`PASS`):** Rewrote `SQLiteStore.list_jobs()` to paginate in SQL (`LIMIT ?`), batched `prune_inference_jobs()`, combined `get_project_summary()` table counts into one query, and bounded `retention.py` plugin directory traversal to 4,096 entries.
- **`ISS-SEC-01` & `ISS-REL-01` (`PASS`):** Bounded `.json.gz` sidecar decompression in `_validate_evidence_file()` to `64 MiB` and fenced active jobs / fresh worker heartbeats in `restore_backup_file()`.
- **`ISS-SEC-02` / `ISS-POT-01` (`PASS`):** Switched fallback `torch.load` in `thermoai/folder_supervision.py` to `weights_only=True`.
- **`ISS-SEC-03` & `ISS-POT-04` (`PASS`):** Explicit reviewer allowlist on `/api/v1/vlm/*` (requiring `operator` for VLM training/Ollama/export and `operator`/`admin` for sensitive `GET` routes); enforced pre-import `https://`, cloud-metadata SSRF blocking, `timeout=5`, and `_JWKS_LOCK` around `PyJWKClient` key resolution in `thermoai/auth.py`.
- **`ISS-SEC-04` (`PASS`):** Explicit `GET`/`HEAD`/`PUT` allowlist (`HEAD -> head_object`) in `S3ObjectStorage` & `GCSObjectStorage` `presign_url` plus parent-symlink validation and atomic temp-file staging in `download_file`.
- **`ISS-SEC-05` (`PASS`):** `coerce()` & `SettingsStore` reject non-empty `"type": "secret"` fields so API keys can only be persisted in encrypted `SecretStore`.
- **`ISS-POT-02` & `ISS-POT-03` (`PASS`):** Verified line-by-line that all 17 dynamic SQL `WHERE`/`IN` builders in `store.py` and `dataset_index.py` concatenate exclusively hardcoded column literals and `?` placeholders with parameterized value bindings; added deterministic `finally: proc.stdout.close()` pipe cleanup and single-instance tunnel guards in `system_integrations.py` and `vlm_trainer.py`.
- **`ISS-REG-01` & `ISS-TEST-01` (`PASS`):** Replaced all 87 remaining silent `except ...: pass` handlers across every non-test `.py` file (`0` remaining), added `Build_Windows_EXE.bat` and `Update_Hosted_Docker.bat` to `deployment.py` `version_consistency`, and expanded `pyproject.toml`, `ci.yml`, and `security.yml` (`bandit --severity-level medium`).
- **Next action:** Extract `HelioRise_v2.9.67.43_cp0009.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and verify accelerated RTX 4090 training throughput.

---

## Release `2.9.67.42` (`cp0008`) — 2026-12-20 (VLM Batch Reclassification Crash Fix, `HR-P1` Embedded DJI XMP + Lawnmower `180°/90°/270°` Registration Recovery & SQLite `LIKE` Escaping)

- **Delivered archive:** `HelioRise_v2.9.67.42_cp0008.zip`
- **Parent archive:** `HelioRise_v2.9.67.41_cp0007.zip`
- **Parent SHA-256:** `f43bbebdd16bf35e652f68802ceb24571c566bd9fd6408dc0f7276ca08508148`
- **Desired outcome:** Audit remaining core runtime modules (`vlm_service.py`, `raw_frame_registration.py` for `HR-P1`, `store.py`, `onnx_detector.py`, `inference.py`, `supervision.py`), resolve every real runtime/geospatial defect without weakening safety gates, add behavioral regression tests, and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (all `286` Python files AST/symtable/SQLite-timeout/duplicate-key verified, **0** silent `except Exception: pass` blocks across all 123 `thermoai/` modules, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `61` sandbox functional/geospatial/ATen-dtype/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field dataset benchmarks pending on workstation hardware)

### Engineering Records (`2.9.67.42` / `cp0008`)
- **`HR-42-VLM-BATCH-01` (Critical — VLM Approved Batch Reclassification Crash in `thermoai/vlm_service.py`):**
  - *Symptom & Root Cause:* Approving a `batch_reclassify_detections` proposal in Standalone VLM Review (`thermoai/vlm_service.py:508-514`) omitted `"class_name"` and `"class_display_name"` from `enriched` (required by `SQLiteStore.batch_reclassify_detections` at `thermoai/store.py:3571-3574`) and passed `notes=rationale` instead of `rationale=rationale` (raising `TypeError: got an unexpected keyword argument 'notes'`).
  - *Fix:* Populated `"class_name"` and `"class_display_name"` from `cmap.model_by_index[ci]` and passed `rationale=rationale` to `store.batch_reclassify_detections`.
  - *Evidence:* `test_vlm_approved_batch_reclassify_detections_end_to_end` verifies full SQLite persistence, proposal consumption, and mechanical-zero temperature reset.
- **`HR-42-REG-POSE-ROT-01` (High — `HR-P1` Embedded/Sidecar DJI XMP Pose, Rational/Bytes EXIF GPS & Lawnmower `180°/90°/270°` Cardinal Rotation + `2x` Pose Window in `thermoai/plugins/raw_frame_registration.py`):**
  - *Root Cause:* (1) `embedded_photo_pose()` checked `str(lat_ref).upper() == "S"`, which failed on `bytes` (`b"S"` -> `"B'S'"`), crashed on `(numerator, denominator)` rational EXIF tuples, and ignored embedded DJI `<x:xmpmeta>` APP1/TIFF-700 packets and sibling `.xmp` sidecars (losing RTK GPS and `GimbalYawDegree`); (2) on `180°` southbound return passes or `±90°` cross-passes, `ALIKED + LightGlue` and CLAHE+SIFT lost matches on upside-down frames, while oblique turn frames exceeding `2 * radius` jumped straight to a low-resolution whole-mosaic thumbnail.
  - *Fix:* Added `_exif_rational_float`, `_decode_exif_ref`, and embedded/sibling XMP RDF extraction in `embedded_photo_pose()`; added yaw-ordered `180°/90°/270°` cardinal rotation fallback in `_match_homography()` that maps keypoints back to exact unrotated `raw_rgb` coordinates BEFORE running full `_estimate_homography_from_pairs` validation (zero relaxation of RANSAC/convexity/anisotropy/PCA/GPS gates); and added a `2x` wider (`4 * radius`, `2400 px`) pose-guided window before whole-mosaic overview fallback.
  - *Evidence:* `test_embedded_photo_pose_parses_dji_xmp_bytes_refs_and_rational_tuples` and `test_cardinal_rotation_point_inversion_and_180deg_return_pass_homography` (`< 1.2 px` corner error on `180°` return-pass frame).
- **`HR-42-SQL-LIKE-01` (Medium — SQLite `LIKE` Wildcard Escaping in `thermoai/store.py`):**
  - *Fix:* Escaped `\`, `%`, and `_` with `ESCAPE '\'` in `SQLiteStore.list_detections_page()` so detection IDs and snake_case class queries filter literally (`det_a1` does not match `detXa1`).
- **Next action:** Extract `HelioRise_v2.9.67.42_cp0008.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and execute RTX 4090 training and M1 raw-frame registration verification.

---

## Release `2.9.67.41` (`cp0007`) — 2026-12-20 (`HR-P2` & `HR-P4` Deep Audit: Review Map Coordinate 422 Fix, Module-Split Integrity, Multi-CRS & Hole-Aware KML/GeoJSON, Token-Cost Telemetry & Package-Wide Zero Silent Exceptions)

- **Delivered archive:** `HelioRise_v2.9.67.41_cp0007.zip`
- **Parent archive:** `HelioRise_v2.9.67.40_cp0006.zip`
- **Parent SHA-256:** `79d7ed42a5eb58d3aa16e6bb6fa0564413abb0e4e4dfa7d3e4926246f0817f48`
- **Desired outcome:** Continue full line-by-line audit across all 123 `thermoai/` modules, 150+ frontend-backend API contracts, geospatial/export pipelines (`HR-P2`), and VLM/AI benchmarking (`HR-P4`); resolve every newly uncovered defect without regressions and export a verified checkpoint archive.
- **Status:** `CHECKPOINT` (all `285` Python files AST/symtable/SQLite-timeout/duplicate-key verified, **0** silent `except Exception: pass` blocks across all 123 `thermoai/` modules, 100% frontend-backend `/api/v1/*` route match, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `58` sandbox functional/geospatial/ATen-dtype/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field dataset benchmarks pending on workstation hardware)

### Engineering Records (`2.9.67.41` / `cp0007`)
- **`HR-41-COORD-01` (High — `ReviewPage` Map Click WGS84/CRS Coordinate Lookup HTTP 422 Fix):**
  - *Symptom & Root Cause:* Clicking the map in `ReviewPage` (`thermoai/web/index.html:21330`) sent `?x=...&y=...` to `/api/v1/runs/{run_id}/tiles/{asset_id}/coordinates`, whereas `thermoai/routes/raster_preview.py:152` declared `pixel_x: float = Query(...), pixel_y: float = Query(...)`. FastAPI rejected every `ReviewPage` click with HTTP 422, causing `.catch(...)` to fall back to pixel-only text (`px (...)`) without WGS84 or Native CRS coordinates.
  - *Fix:* Updated `ReviewPage` to send `pixel_x` and `pixel_y`, updated `get_native_pixel_coordinates` (`thermoai/routes/raster_preview.py`) to accept both `pixel_x`/`pixel_y` and `x`/`y` query parameters, and added `-180.0 <= lon <= 180.0` bounds validation.
- **`HR-41-MOD-SPLIT-01` (High — `split_multi_module_footprint_detections` Partial-Fragment Data-Loss Guard, `HR-P2`):**
  - *Root Cause:* When a single-module OBB intersected 2 footprints in `STRtree` but one intersection was a degenerate boundary touch/line (`rect.geom_type != "Polygon"`), `split_multi_module_footprint_detections` (`thermoai/module_association.py:391-410`) appended the single surviving fragment immediately inside the loop (potentially renaming it `-m2` if `part_i == 2`) instead of preserving the unsplit detection.
  - *Fix:* Collected valid polygon fragments in `candidate_parts` first and only replaced `det` when `len(candidate_parts) >= 2`, numbering emitted parts `1..k` sequentially and keeping `det` untouched otherwise.
- **`HR-41-KML-CRS-01` (High — Multi-CRS GeoJSON/KML Export, KML `<innerBoundaryIs>` Holes & `errcheck=True` PROJ Validation, `HR-P2`):**
  - *Fix:* Updated `build_inference_geojson` and `_kml_from_geojson` (`thermoai/export.py`) to validate PROJ transforms with `errcheck=True`, preserve optional `interior_rings`/`holes` in both RFC 7946 GeoJSON and OGC KML (`<innerBoundaryIs>`), attach per-feature `geometry_source_crs`, and normalize both `crs` and `crs_wkt` in `orthomosaic_crs` across multi-CRS exports.
- **`HR-41-TOK-BENCH-01` (High — VLM & AI Advisor Token-Cost & Latency Telemetry, `HR-P4`):**
  - *Fix:* Normalized `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`) across OpenAI-compatible, Anthropic (`input_tokens`/`output_tokens`), and native Ollama (`prompt_eval_count`/`eval_count`) plus `latency_ms` in `thermoai/ai_provider.py`, and exposed per-call and per-model token totals + `avg_tokens_per_crop` in `thermoai/vlm_service.py` (`/api/v1/vlm/chat` and `/api/v1/vlm/compare`).
- **`HR-41-SILENT-01` (Medium — Package-Wide Elimination of Remaining 61 Silent `except Exception: pass` Blocks, `API-05`):**
  - *Fix:* Replaced all 61 remaining silent `except Exception: pass` blocks across the remaining 24 `thermoai/*.py` modules with `logging.getLogger(__name__).debug(..., exc_info=True)`, verified by `test_package_wide_zero_silent_except_exception_pass` across all 123 `thermoai/` modules.
- **Next action:** Extract `HelioRise_v2.9.67.41_cp0007.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and execute RTX 4090 YOLO26m-OBB + Qwen3-VL training and `/api/v1/vlm/compare` token/latency benchmark.

---

## Release `2.9.67.40` (`cp0006`) — 2026-12-20 (Complete `FE-01..08`, `API-01..05`, `TRN-01..11` / `BUG-01..13`, `GIS-01..04` & `PKG-01` Audit Closure)

- **Delivered archive:** `HelioRise_v2.9.67.40_cp0006.zip`
- **Parent archive:** `HelioRise_v2.9.67.39_cp0005.zip`
- **Parent SHA-256:** `3ceb4932cdbdfc9d8ab707af6eeb70989baf1cb1c6e40ffbccc8d3b7e2730dec`
- **Desired outcome:** Audit every finding in the Gemini Helium Remediation Specification (`FE-01..08`, `API-01..05`, `TRN-01..11`, `BUG-01..13`, `GIS-01..04`, `PKG-01`, and PDF Sections 3.1–3.6) and close every remaining gap or connected-component edge case without regressions.
- **Status:** `CHECKPOINT` (all `284` Python files AST/symtable/SQLite-timeout/duplicate-key verified, zero silent `except Exception: pass` across all audited route/VLM modules, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `53` sandbox functional/ATen-dtype/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field benchmarks remain pending on workstation hardware)

### Item-by-Item Reconciliation Matrix (`FE-01..08`, `API-01..05`, `TRN-01..11` / `BUG-01..13`, `GIS-01..04`, `PKG-01`)
- **`FE-01` (`PASS`):** Escaped all raw `0x0A` newlines in JS string literals; guarded by full-bundle JS lexer (`test_v2_9_67_31_strict_js_syntax_and_metrics_wiring.py`).
- **`FE-02` (`PASS`):** `GET /api/v1/jobs` implemented in `thermoai/routes/job_lifecycle.py` and wired to `fetchCompletedTrainingExperimentJobs()`.
- **`FE-03` (`PASS` — enhanced in `2.9.67.40`):** Added `VAL/ANGLE_LOSS` column to the Epoch Metrics table so all 8 loss series (4 train + 4 val) match across table, loss chart, and CSV export.
- **`FE-04` (`PASS` — hardened in `2.9.67.40`):** Unified `ReviewPage` transient state reset (`selectedId`, `multiSelectedIds`, `deletedItems`, `dirtyCount`, `undoStack`, `mapCoordReadout`, `vlmPatternsInfo`, `zoom`, `pan`, `polyDraft`, `panning`, `movingBox`, `dragBox`, `page`) after all `useState` declarations on `[activeJobId, activeRunId, assetPath]`.
- **`FE-05` (`PASS` — hardened in `2.9.67.40`):** Updated `api()` to rethrow `AbortError` instead of wrapping cancelled fetches as `"Local backend unreachable"`, and attached `AbortController` + `cancelled` cleanup across `AiWorkspace`, `ReviewPage` (`defect-guidance` + coordinate click), `TrainWorkspace`, and `TrainSetupView`.
- **`FE-06` (`PASS` — enhanced in `2.9.67.40`):** Added `PAUSED` vs `LIVE` subtab badges in `TrainWorkspace` alongside `TrainSetupView`, `MetricsView`, and `mcp_server.py` `effective_status="paused"`.
- **`FE-07` (`PASS`):** All 33+ CSS utility rules verified (`0` missing selectors across all JSX `className` tokens in `thermoai/web/index.html`).
- **`FE-08` (`PASS` — closed in `2.9.67.40`):** Consolidated duplicate `mcpInstallCmd` copy controls into a single `"Copy install command"` button in `AiWorkspace` MCP Connector and wired a live `/api/v1/system/integrations` & Gmail OAuth Callback (`/api/v1/system/email/gmail/callback`) status panel into `SettingsWorkspace` (`RuntimeDockerView`).
- **`API-01` (`PASS` — hardened in `2.9.67.40`):** Removed the `*_onnx_package.zip` filename-suffix bypass in desktop `GET /api/v1/model/export-onnx-zip`; desktop downloads must reside inside `app_home`, configured `RunsDir`, or `exported_onnx_zips`.
- **`API-02` (`PASS` — hardened in `2.9.67.40`):** Added `_sweep_expired_ds_zips` on `GET /api/v1/dataset/export-zip/status/{task_id}` as well as task creation, plus immediate `tmp_dir` cleanup if `_bg_zip` fails.
- **`API-03` (`PASS`):** `enforce_inference_only_boundary` blocks `/api/v1/train*`, `/api/v1/dataset*`, `/api/v1/labels*`, `/api/v1/annotation/export*`, `/api/v1/model/export-onnx*`, `/api/v1/vlm/export-sft-rag`, and `/api/v1/vlm/sft-packages*`.
- **`API-04` (`PASS` — hardened in `2.9.67.40`):** Hosted `403` `reject_linked_path_components`, `pf_neg_samples` + `pf_review_yamls` (both `reviewed_missed_issues` & `reviewed_confirmed_positives`), `TrainDevice` resolution, and debug logging.
- **`API-05` (`PASS` — closed in `2.9.67.40`):** Replaced all 48 silent `except Exception: pass` blocks across `detection_actions.py`, `detection_exports.py`, `system_integrations.py`, `vlm_service.py`, `vlm_trainer.py`, and `hybrid_pipeline.py` with `logger.debug(..., exc_info=True)`.
- **`TRN-01..11` & `BUG-01..13` (`PASS` — `TRN-03` enhanced in `2.9.67.40`):** `tp_root` lineage (`TRN-01`), live CUDA probe (`TRN-02`), pretrained OBB backbone transfer + deterministic `rng.shuffle(train_images)` in `train.txt` for `Rect=True` multi-class/feedback/negative mixing (`TRN-03`), resilient worker heartbeat (`TRN-04`), `install_folder/logs/<log_file>` log resolution (`TRN-05`), `technology_filter` & deduplicated classwise logging (`TRN-06`), 1D/2D/3D stride alignment + exact `0.0625` float32 NWD (`TRN-07`), YAML + DDP env model options (`TRN-08`), `normalize_module_type` & fail-closed validation leak hashing (`TRN-09`), `copy.deepcopy(settings.get())` & shared `resolve_is_cuda_device` (`TRN-10`), and POSIX case-insensitive paths + lazy `folder_supervision` imports + `O(1)` cached Freeze-BN (`TRN-11`).
- **`GIS-01..04` & `PKG-01` (`PASS` — `GIS-01/02` & `PKG-01` enhanced in `2.9.67.40`):** Safe edge-window clamping + adaptive `0.78` mutual-nearest-neighbor SIFT fallback before LightGlue/PyCOLMAP (`GIS-01`); GPS/POS drift gate + `det > 0` + convex quad + opposite-edge/aspect-anisotropy bounds + PCA non-collinear inlier gate (`GIS-02`); 0 duplicate dict keys (`GIS-03`); 100% `sqlite3.connect(..., timeout=...)` (`GIS-04`); compatible `torch`/`torchvision` version ranges, `install_torch`/`tifffile` in `SolarPV.spec`, and Windows DLL/`rasterio.libs` path diagnostics in `deployment.py` (`PKG-01`).
- **Next action:** Extract `HelioRise_v2.9.67.40_cp0006.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, verify **Preflight Gate** passes, and run RTX 4090 training.

---

## Release `2.9.67.39` (`cp0005`) — 2026-12-20 (`c10::Half` vs `float` Bias Hotfix with `AMP=True` Preserved)

- **Delivered archive:** `HelioRise_v2.9.67.39_cp0005.zip`
- **Parent archive:** `HelioRise_v2.9.67.38_cp0004.zip`
- **Parent SHA-256:** `f784715b7b6972e8b5e75c5386106b8e3640607c7c91c504ba1a1e54eed6b030`
- **Desired outcome:** Resolve `TrainingExecutionError: Input type (struct c10::Half) and bias type (float) should be the same` on Windows WS14 RTX 4090 while keeping `AMP=True` enabled for `<2.5h` Mixed Precision training.
- **Status:** `CHECKPOINT` (all `283` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.8k lines, and `49` sandbox functional/ATen-dtype/preflight gates passed; live WS14 RTX 4090 run pending)

### Engineering Records (`2.9.67.39` / `cp0005`)
- **`HR-39-AMP-01` (Critical — `Input type (struct c10::Half) and bias type (float) should be the same` Root Cause & Fix):**
  - *Symptom & Reproduction:* Starting a training job in `v2.9.67.38_cp0004` failed inside `execute_training_job` -> `run_production_training_preflight()` -> `verify_supervision_and_optimizer_math_oracle()` (`thermoai/training_preflight.py:74..83`), where `se_mod = SEChannelAttention(32, reduction=8)` (FP32 `float` weights & biases) was called on `x_fp16 = torch.randn(..., dtype=torch.float16)` (`struct c10::Half` on Windows MSVC) outside `autocast`, triggering ATen `Convolution.cpp`'s `Input type (struct c10::Half) and bias type (float) should be the same`. The same mismatch could also occur during un-autocasted FP16 validation/export if `se_blocks` remained FP32 while inputs were FP16.
  - *Fix & Rationale:* Updated `SEChannelAttention.forward()` (`thermoai/yolo26_obb.py`) to pool spatial `HxW -> 1x1` first in `x.dtype`, align the `(B, C, 1, 1)` vector to each `1x1` `Conv2d`'s exact `bias`/`weight` dtype and device before convolution, and cast the `1x1` gate back to `x.dtype`; updated `attach_se_attention_to_nn_model()` to match `head`'s parameter dtype as well as device. `AMP=True` remains enabled.
  - *Evidence:* `tests/test_v2_9_67_39_amp_half_bias_dtype_and_se_oracle.py` reproduces `Input type (struct c10::Half) and bias type (float) should be the same` on unaligned `Conv2d` and verifies `SEChannelAttention.forward` across `(FP32 mod, FP16 input)`, `(FP32 mod, FP32 input)`, `(FP16 .half() mod, FP16 input)`, and `(FP16 .half() mod, FP32 input)`.
- **`HR-39-AMP-02..03` (High — Master FP32 Checkpoint Unification, Missing `np` Import in Preflight Oracle & Fail-Safe Wrapper):**
  - *Root Cause:* `training_preflight.py` line 88 referenced `np.array(...)` inside `verify_supervision_and_optimizer_math_oracle()` without importing `numpy as np` in `thermoai/training_preflight.py`, and had no `try/except` wrapper; additionally, FP16-saved `.pt` checkpoints loaded via fallback `torch.load` in `FolderMaskOBBTrainer.get_model()` needed explicit `.float()` unification before `GradScaler` setup.
  - *Fix:* Added `import numpy as np` and a fail-safe `try/except` wrapper in `thermoai/training_preflight.py`, added `model = model.float()` at the end of `FolderMaskOBBTrainer.get_model()` plus `_MaskAwareBCE` target dtype and L1 `float32` alignment in `thermoai/folder_supervision.py`, and added pre-Ampere CUDA `bf16 -> fp16` fallback in `thermoai/vlm_trainer.py`.
- **Next action:** Extract `HelioRise_v2.9.67.39_cp0005.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, keep **`AMP = ON`** (`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`), click **Preflight Gate** to confirm `PASS`, and click **Start Training**.

---

## Release `2.9.67.38` (`cp0004`) — 2026-12-20 (Deep Audit: SE Channel Attention, NWD + ProbIoU Loss, Ignore Mask, Freeze-BN, VLM Training Studio & Docs Reconciliation)

- **Delivered archive:** `HelioRise_v2.9.67.38_cp0004.zip`
- **Parent archive:** `HelioRise_v2.9.67.37.zip`
- **Parent SHA-256:** `19c759e8e5c6bf735e05ebd180b2241caa04a2f46bd3a28d7bc8f6ae082ee025`
- **Desired outcome:** Audit and verify SE Channel Attention, NWD + ProbIoU loss, Incomplete-Label Ignore Mask, Freeze BatchNorm Stats, VLM Training Studio, and active modules/docs line-by-line without regressions.
- **Status:** `CHECKPOINT` (all `282` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.8k lines, and `47` sandbox functional/math/preflight gates passed; live WS14 Windows 24 GB GPU YOLO + VLM execution and `HR-P1..P4` field benchmarks pending on workstation hardware)

### Engineering Records (`2.9.67.38` / `cp0004`)
- **`HR-38-NWD-01` (Critical — NWD + ProbIoU 2D Gaussian Bures-Wasserstein Determinant & AMP `fp16` Overflow):** In `thermoai/folder_supervision.py:_NWDProbIoUBboxLoss.forward`, `sqrt_det_prod` used `0.25 * |wp*hp*wt*ht|` instead of `0.0625` (`1/16`), clamping shape/angle covariance $W_2^2$ to `0.0` on nearby boxes, while `float16` covariance products `ap * at > 65504` could overflow on boxes `> 32 px` under `amp=True`. Fixed constant to `0.0625`, promoted NWD covariance math to `float32`, and aligned `stride_batched` in the DFL-free L1 branch.
- **`HR-38-SE-01` (High — SE Channel Attention Saddle-Point Freeze, AMP Dtype & Hook Idempotency):** Zero-initialized `SEChannelAttention.fc[3]` with `alpha = 0.20` (`thermoai/yolo26_obb.py`), preserving step-0 identity (`y == x`) while delivering immediate non-zero Batch-1 gradients into `fc[3]`; cast `alpha` and `fc(x)` to `x.dtype` under `fp16`/`bf16`; and added `_ensure_single_se_pre_hook` across `ModelEMA` updates and checkpoint reloads.
- **`HR-38-SUP-01..02` (High — Incomplete-Label Ignore Mask DDP/Checkpoint Propagation & `O(1)` Every-Batch Freeze-BN):** Added `SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON` environment propagation in `active_training_model_options()` plus durable `model.yaml["heliorise_train_options"]` persistence inside `FolderMaskOBBTrainer.get_model()`; cached `_cached_bn_modules` for every-batch `.eval()` enforcement when `freeze_bn_stats=True`; and expanded `verify_supervision_and_optimizer_math_oracle()` (`thermoai/training_preflight.py`) to verify SE, NWD, Ignore-Mask, and Freeze-BN.
- **`VLM-BUG-01..07` (Critical/High — Full VLM Training Studio Closure):** Added `_vlm_env_has_package()` scanning isolated `<SOLARPV_HOME>/venv_vlm_lora` for `qwen_vl_utils`, `llamafactory`, and `unsloth`; wired `install_torch.py` + `bitsandbytes` into `VLMTrainingManager.install_lora_dependencies()` and `Install_VLM_LoRA_Components.bat` (added to `deployment.py` preflight); omitted LoRA keys when `finetuning_type == "full"`, set Windows `dataloader_num_workers=0`, added `trust_remote_code: true` to merge YAMLs, and auto-adapted `qwen3_vl` -> `qwen2_vl` on legacy LLaMA-Factory builds; closed PIL handles in `train_unsloth_qwen3vl_lora.py`; recorded `source_class` on false-positive SFT targets for per-class insights; used `terminate_process_tree()` on VLM cancel; and preserved `0` numeric inputs in `TrainVlmWorkspace` UI.
- **Next action:** Extract `HelioRise_v2.9.67.38_cp0004.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, run **Preflight Gate** (confirming the expanded 6-part Math Oracle passes), and start YOLO26m-OBB (`IR · 24GB Fast`) and Qwen3-VL training.

---

## Release `2.9.67.37` — 2026-12-20 (Live Epoch-1 Metrics Streaming, Stale-Server UI Guard, Windows `cache=disk` Fix & `<2.5h` 24GB GPU Preset)

- **Delivered archive:** `HelioRise_v2.9.67.37.zip`
- **Parent archive:** `HelioRise_v2.9.67.36.zip`
- **Parent SHA-256:** `ba28ee83d014c24d1e1c48f0c9a74b88e1ea2df9f2d9c65cc3ba6f3308581542`
- **Desired outcome:** Ensure launching `2.9.67.37` serves the updated UI rather than reusing an older background server or stale browser cache, stream batch progress and live training losses into the table and loss chart during Epoch 1, eliminate Windows `cache=disk` `[WinError 5]` and `replay_bank` `[Errno 2]` failures seen on WS14 RTX 4090, and provide a 1-click `<2.5h` 24GB GPU preset (`60` epochs, `Batch=16`, clean thermal hyperparameters).
- **Status:** `CHECKPOINT` (all `281` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.8k lines, and `40` sandbox functional/preflight gates passed; live WS14 RTX 4090 run pending)

### Engineering Records (`2.9.67.37`)
- **`HR-37-UI-01..03` (Critical — Stale Port `8765` & Fast-Upgrade Package Sync):** Added `pip install --no-deps "%APP_DIR%"` to `[Fast Upgrade]` in `Launch_Solar_PV_Thermography_Detection_App.bat`; checked `version` / HTML `appVersion` in `run_api._probe_existing_instance()` so a minimized older server on port `8765` is not reused; added `?v=2.9.67.37` to browser launch URLs and `no-store` headers on `thermoai/routes/ui_root.py`.
- **`HR-37-MET-01..03` (High — Real-Time Epoch-1 Batch Progress & Live Loss Table/Chart):** Tracked `batch_in_epoch` and `len(train_loader)` via `on_train_epoch_start`/`on_train_batch_end` in `thermoai/yolo26_obb.py`, extracted named losses via `trainer.label_loss_items(trainer.tloss, prefix="train")` in `thermoai/training_live_metrics.py`, and rendered live in-progress epoch rows (`displayEpochs`) in both the Epoch Metrics table and Training/Validation Loss chart in `thermoai/web/index.html`.
- **`HR-37-TRN-01..05` (Critical — Windows `cache=disk` Crash Fix, Replay Protection & `<2.5h` Preset):** Overrode `cache="disk"` to `False` on Windows NTFS in `FolderMaskOBBTrainer.build_dataset()` (`thermoai/folder_supervision.py`); moved `update_replay_bank()` post-train (`thermoai/training_job_runner.py`) and protected active `train.txt` paths (`thermoai/training.py`); deduplicated identical remapped tile OBB rows (`thermoai/dataset_builder.py`); marked `Label_Smoothing` `legacy=True` and passed integer `imgsz` when square; added `ir_gpu_fast_2h` (`60` ep, `Batch=16`) + unsafe-setting reset banner (`thermoai/settings.py`, `thermoai/web/index.html`).
- **Next action:** Extract `HelioRise_v2.9.67.37.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`** in **Train → Setup & Run**, click **Scan & Prepare**, and click **Start Training**.

---

## Release `2.9.67.36` — 2026-12-20 (End-to-End Supervision Mask & Stage-1 Technology Remapping Closure)

- **Delivered archive:** `HelioRise_v2.9.67.36.zip`
- **Parent archive:** `HelioRise_v2.9.67.35.zip`
- **Parent SHA-256:** `b8d67634725460c7b12f29065a708a43a83108575760c3a6650905d5edec1f4a`
- **Desired outcome:** Verify and close every remaining supervision-mask, Stage-1 technology-remapping, and registration bug across Make Dataset, Grayscale Mirroring, Canvas Annotation Export, Training/Replay, and Single/Batch Detection & Review exports with zero feature removals.
- **Status:** `CHECKPOINT` (all 280 Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.7k lines, and 33 sandbox functional/preflight gates passed; Windows 24 GB GPU runtime & `HR-P1..P4` field benchmarks pending on WS14)

### Engineering Records (`2.9.67.36`)
- **`HR-36-REM-01` (Critical — Single & Batch Detection Hybrid Pass-2 Target Class):** Wired `module_type` into `InferenceConfig` from `inference_job_runner.py` and `batch_detect_compare.py` so `detect_thermal_hotspot_proposals()` emits `cell_failure` (`21`) on Thin-Film sites and `hotspot` (`1`) on Poly/other sites.
- **`HR-36-REM-02` (Critical — Review Manual Missed Issues, Edits & Server Undo Parity):** Guarded `save_reviewed_missed_issue()` and `edit_detection_action()` against technology-excluded classes, persisted consolidated `train_cls_idx` identically in SQLite and `reviewed_missed_issues`/`reviewed_confirmed_positives` training tiles, and re-synced confirmed-positive feedback on `Server Undo` (`thermoai/routes/detection_actions.py`).
- **`HR-36-REM-03..04` (Critical — Canvas Annotation & Grayscale Mirror Label/YAML Mask Alignment):** Applied `consolidate_class_index_for_technology()` to `.txt` labels and `known_active_classes` in `export_dataset()` and `export_folder_dataset()` (`thermoai/annotation.py` + additive technology/consolidation controls in `CanvasAnnotatorView`), guarded `sync_confirmed_positive_feedback_for_detection()` against excluded classes, and updated `grayscale_dataset._rewrite_yaml()` so `consolidate_module_type` updates `module_type`, `known_absent_classes`, `remapped_absent_classes`, and `known_active_classes` in `data.yaml`.
- **`HR-36-REM-05..07` (High — Review YOLO Export, Replay Invariant & GPS-Prior Registration Gate):** Mapped `mixed` inference runs to training-safe `other` and remapped `.txt` labels in `export_reviewed_yolo_dataset_zip()` (`thermoai/routes/detection_exports.py`); enforced `known_absent_classes` subset invariant in `update_replay_bank()` (`thermoai/training.py`); and gated `OrthomosaicRegistrar.register()` global-overview fallback against camera GPS/POS coordinates (`thermoai/plugins/raw_frame_registration.py`).
- **Next action:** Extract `HelioRise_v2.9.67.36.zip` on WS14, run `Launch_Solar_PV_Thermography_Detection_App.bat`, press `Ctrl+F5`, and start the GPU YOLO26m-OBB training and batch orthomosaic runs.

---

## Release `2.9.67.35` — 2026-12-20 (Launcher, Batch Processing, Pretrained Training Transfer & Full-App Hardening)

- **Delivered archive:** `HelioRise_v2.9.67.35.zip`
- **Parent archive:** `HelioRise_v2.9.67.34.zip`
- **Parent SHA-256:** `ef5e1059c813bda99f2c68e69e2b35cc8532d67002a217260fc5d7629ae9a164`
- **Desired outcome:** Additive-only resolution (zero feature removals) of all launcher, batch processing, fresh-run training convergence, API confinement, `HR-P1` edge-crop/homography, SQLite timeout, and frontend CSS/state issues ahead of live workstation training and full-app demo.
- **Status:** `CHECKPOINT` (all sandbox static, AST/symtable, strict JS lexer, 0-missing-CSS, and 33 targeted functional/preflight gates passed; Windows 24 GB GPU runtime execution and real-flight `HR-P1..P4` benchmarks remain pending on WS14)

### Engineering Records (`2.9.67.35`)
- **`HR-35-LNCH-01..03` (High — Launcher & Preflight):** Filtered `WARNING:`/`DEPRECATION:` pip stderr banners in `thermoai/deployment.py:evaluate_pip_check_output()` so ignored `llamafactory`/`gradio` conflicts cannot trip `[4/6]`; gated `[Fast Upgrade]` in `Launch_Solar_PV_Thermography_Detection_App.bat` on `deployment_preflight.py --skip-pip-check` with automatic self-heal fallback; cleared `FAST_READY_MARKER` and printed `application.log` tail on startup failure; ensured `$StateDir` and `%INSTALL_DIR%` exist in `Resolve_Application_Folder.ps1` and `Install_Training_Components.bat`; pre-cached `yolo26m-obb.pt` in `Install_Training_Components.bat`; added `install_torch` and `tifffile` to `SolarPV.spec`. *Rollback:* Revert launcher/deployment hunks to `2.9.67.34`.
- **`HR-35-TRN-01..05` (Critical — Pretrained OBB Backbone Transfer & Training Stability):** Added `_resolve_or_download_pretrained_obb_weights()` in `thermoai/yolo26_obb.py`, recorded `pretrained_weights_path` in `heliorise_train_options`, and loaded it directly in `FolderMaskOBBTrainer.get_model()` (`thermoai/folder_supervision.py`) when `weights is None` so Ultralytics YAML-initialized `self.ckpt=None` runs never discard pretrained backbone weights; restricted `0`-epoch ignore warmup to same-`nc` (`41`-class) checkpoints; deduplicated nested feedback YAMLs and ordered primary colour datasets before grayscale mirrors in `thermoai/training.py`; copied `training.log` inside `finally:`; made `run_training_worker.py` heartbeats resilient (`continue` on transient errors). *Rollback:* Set `pretrained_backbone=False` or revert to `2.9.67.34`.
- **`HR-35-BAT-01..04` (High — Batch Detect & Make Dataset):** Added `_BATCH_EXCLUDED_DIRS` and `.building*` pruning plus guaranteed `finally: adapter.close()` VRAM release in `thermoai/batch_detect_compare.py`; removed 3 duplicate literal manifest keys in `thermoai/dataset_builder.py`; added `lastScannedBatchKeyRef` invalidation and >80 KB Make Dataset `<pre>` compaction in `thermoai/web/index.html`.
- **`HR-35-APP-01..05` (High — API, GIS `HR-P1`, SQLite & Full UI CSS):** Added `GET /api/v1/jobs` (`thermoai/routes/job_lifecycle.py`); confined desktop `export-onnx-zip` (`thermoai/routes/onnx_export.py`); added TTL + post-download cleanup for async dataset ZIPs (`thermoai/routes/dataset_build.py`); expanded `SOLARPV_INFERENCE_ONLY=1` and `/api/v1/train/preflight` parity (`thermoai/api.py`); clamped `HR-P1` pose-guided edge search windows and enforced `det > 0` + convex projected corner gates (`thermoai/plugins/raw_frame_registration.py`); set `timeout=30.0` on all remaining `sqlite3.connect()` calls; reset `ReviewPage` zoom/pan/polyDraft/page on site switch; injected all 21 remaining CSS utility classes (`0` undefined classes across the entire 32,500-line bundle).
- **Next action:** Extract `HelioRise_v2.9.67.35.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, press `Ctrl+F5`, run **Preflight Gate** + **Start Training** in **Train → Setup**, and verify Epoch 1–5 loss drop with pretrained `yolo26m-obb.pt` backbone transfer.

---

## Release `2.9.67.34` — 2026-12-20 (Full-Width HiDPI Metrics Charts & Complete MetricsView CSS Coverage)

- **Delivered archive:** `HelioRise_v2.9.67.34.zip`
- **Parent archive:** `HelioRise_v2.9.67.33.zip`
- **Parent SHA-256:** `8413c407f3457aa3b09d7160cf07c03ff6ebf033f0cd4698cdb5a4baff0ff160`
- **Status:** `CHECKPOINT` (full-width stacked HiDPI Loss & Validation Quality charts with inline bar-swatch legends & hover values implemented, and all missing MetricsView CSS classes injected so mAP progress-bar tracks & cyan KPIs render cleanly; Windows GPU runtime & HR-P1..P4 remain open)

### Engineering Records (`2.9.67.34`)
- **`HR-34-MV-01` (Visual Parity & Chart Crispness):** Replaced the cramped 50/50 split charts with full-width stacked dark chart cards (`#070d19`, `270px` tall) using `devicePixelRatio` + `ResizeObserver` scaling, top horizontal line-swatch legends with live/hovered values, 2.5px curves, right-side endpoint labels, and interactive crosshair tooltips.
- **`HR-34-MV-02` (Zero Missing MetricsView CSS Classes):** Injected all 11 previously missing CSS utility classes (`bg-slate-800`, `bg-slate-900/80`, `bg-emerald-400`, `text-cyan-400`, `text-emerald-400`, `text-cyan-300/80`, `hover:bg-cyan-500/10`, `mb-2`, `text-[12.5px]`, `gap-x-4`, `gap-y-1.5`) plus explicit bar-track colors so classwise mAP@50 & mAP@50–95 horizontal bar tracks and bold cyan KPI numbers render cleanly.

---

## Release `2.9.67.33` — 2026-12-20 (Audit Patch Execution: BUG-01..BUG-13 + Frontend-to-API Contract Hardening)

- **Delivered archive:** `HelioRise_v2.9.67.33.zip`
- **Parent archive:** `HelioRise_v2.9.67.32.zip`
- **Parent SHA-256:** `cce136ce48cdfd103a1720d72c51707682e4f4c815371138fb9e8a709cbfa36a`
- **Status:** `CHECKPOINT` (all 13 verified training/supervision/runner defects BUG-01..BUG-13 and all Phase-3 frontend/API contract gaps resolved & guarded in sandbox; Windows 24 GB GPU fresh-run validation & HR-P1..P4 remain open)

### Completed Engineering Records (`2.9.67.33`)
- **`BUG-01` (P0):** Added first-class `reviewed_confirmed_positives` (`tp_root`) project-level lineage aggregation and validation in `thermoai/training_job_runner.py`.
- **`BUG-02` & `BUG-11` (P0/P2):** Unified `resolve_is_cuda_device()` in `thermoai/yolo26_obb.py`, replaced hardcoded `cuda_available=True` in `training_job_runner.py` with live `torch.cuda.is_available()` and clean `auto`→`cpu` fallback, and fixed `"auto"` / `","` FP16 handling in `predict_batch()`.
- **`BUG-03` (P0):** Added `pretrained_backbone: bool = True` and `_resolve_local_pretrained_obb_weights()` in `thermoai/yolo26_obb.py` so fresh runs transfer local `yolo26{scale}-obb.pt` backbone/neck weights into the 41-class model while keeping final classification heads fresh.
- **`BUG-04` & `BUG-05` (P1):** Added `technology_filter` to `YOLO26OBBConfig`, passed normalized `tech_filter` from `training_job_runner.py`, consolidated `classwise_metrics.json` inside `write_classwise_metrics()` (`training_live_metrics.py`), deduplicated `cw_sig` before disk writes, and eliminated duplicate `print()` log tables.
- **`BUG-06`, `BUG-07`, `BUG-13` (P1/P2):** Fixed 2D `(B, A)` stride indexing in `_NWDProbIoUBboxLoss` (`_align_nwd_stride_tensor`), persisted `heliorise_train_options` inside generated model YAMLs for DDP spawn workers (`_resolve_model_training_options`), guarded heavy `torch`/`ultralytics` top-level imports so `folder_supervision_manifest_path` works without torch, and froze BatchNorm once per epoch instead of every batch.
- **`BUG-08`, `BUG-09`, `BUG-10`, `BUG-12` (P1/P2):** Normalized `tech_filter` via `normalize_module_type()`, made replay leak-prevention scanning/hashing fail closed on validation errors and warn on unreadable files, deep-copied `settings.get()` before per-request overrides, and added POSIX case-variant `Data.yaml`/`Labels/`/`.TXT` resolution in `thermoai/training.py`.
- **Frontend-to-API Contracts (Phase 3):** Added 4th OBB `train/angle_loss` & `val/angle_loss` to `MetricsView` (chart, table, CSV), injected the 4 missing layout CSS classes (`0` missing across bundle), normalized `effective_status="paused"` in `subscribeJobLifecycle` & MCP `_job_summary`, and added `AbortController` + generation guards on Review Map tiles & CRS coordinate lookups.

---

## Release `2.9.67.32` — 2026-12-20 (Final Metrics Endpoint & Live-Hero Wiring Fix)

- **Delivered archive:** `HelioRise_v2.9.67.32.zip`
- **Parent archive:** `HelioRise_v2.9.67.31.zip`
- **Parent SHA-256:** `0c39442c434ec06e697233918037c7a92332426fde1180e6e9c6b889f0e260ae`
- **Status:** `CHECKPOINT` (100% of Metrics page endpoints verified against real backend routes, Live Hero banner decoupled from Follow live, and strict full-bundle JS lexer passed with 0 errors; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.32`)

#### `HR-32-MV-01` — Fix Broken `/api/v1/jobs?` 404 Route & Decouple Live Hero Polling from `Follow live` (High)
- **Findings during full 115-endpoint UI-to-backend route audit on `v2.9.67.31`:**
  1. `MetricsView` ("Compare completed AI experiments") and `AiWorkspace` ("Use Latest Completed") called `GET /api/v1/jobs?kind=training`, which does not exist in FastAPI (`404`). Real route is `GET /api/v1/projects/{project_id}/jobs`.
  2. `MetricsView`'s `pollLive` returned early when `followLive === false`, hiding the **LIVE TRAINING** hero banner and **Jump to Live Run →** button whenever a user browsed an older run or clicked **Clear metrics**.
- **Change & rationale:** Added `fetchCompletedTrainingExperimentJobs()` using `GET /api/v1/system/integrations` -> `GET /api/v1/projects/{project_id}/jobs`, decoupled `globalLiveState` / `liveBanner` polling from `followLive` (while keeping run auto-switching gated by `followLive`), and propagated live status back to `TrainWorkspace` tab badges via `onLiveModeChange`.

---

## Release `2.9.67.31` — 2026-12-20 (HOTFIX Blank-Page JS Syntax Errors + Strict JS Lexer + Metrics Wiring & v2.9.59 Metrics Elements)

- **Delivered archive:** `HelioRise_v2.9.67.31.zip`
- **Parent archive:** `HelioRise_v2.9.67.30.zip`
- **Parent SHA-256:** `40b283628682cd099719e4b53435c6e99b61b79067fb2f0918b9cc9d7fe6a0bb`
- **Status:** `CHECKPOINT` (all 3 unescaped-newline JS syntax errors fixed and strictly verified across every `<script>` block, backend/UI metrics live/paused/sequential wiring fixed, and v2.9.59 Metrics UI elements added; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.31`)

#### `HR-31-HOTFIX-01` — Fix Blank Dark Page Caused by 3 Unescaped Newlines in JS String Literals (Critical)
- **Reproduction:** Opening `http://127.0.0.1:8765` on `v2.9.67.30` showed an empty dark page (`image_3a0a3a.png`) because Chrome rejected the main `<script>` with `SyntaxError: Invalid or unexpected token`.
- **Root cause:** Three `.join("\n")` calls added in `v2.9.67.30` (`ReviewPage` VLM patterns, `RuntimeDockerView` hosted files, and `MetricsView` Epoch CSV) were written in non-raw Python strings, emitting literal newlines inside JS `"..."` strings, and the earlier lexer did not reject raw newlines inside single/double-quoted strings.
- **Change & rationale:** Fixed all 3 string literals to `.join("\n")` using raw Python strings and added `tests/test_v2_9_67_31_strict_js_syntax_and_metrics_wiring.py::test_zero_js_syntax_and_unescaped_newline_bugs_across_entire_bundle` to scan 100% of all `<script>` blocks strictly.

#### `HR-31-MV-01` — End-to-End Metrics Connection Audit Fixes & v2.9.59 Metrics UI Elements (High)
- **Findings & fixes:**
  1. `thermoai/training_worker_services.py`: Added `"paused": "running"` to `status_map` in `update_training_snapshot()` so paused worker state persists reliably.
  2. `thermoai/web/index.html`: Unified `isSequentialLivePayload()` & `isSequentialRunRecord()` across `TrainWorkspace` and `MetricsView` so preparing/paused/running sequential runs match `sequential_class_finetuning` before `stage_*` folders exist on disk.
  3. Added v2.9.59 Metrics UI elements additively: **LIVE TRAINING** hero banner with batch progress bar & `Jump to Live Run →`, `Standard Runs (N)` / `Sequential Runs (N)` quick-switch pills + status badge, `Clear metrics`, `Auto-delete runs > 12h`, and collapsible **Compare completed AI experiments** card in Standard Metrics.

---

## Release `2.9.67.30` — 2026-12-20 (Additive-Only v2.9.59 UI Regression Audit & Recovery)

- **Delivered archive:** `HelioRise_v2.9.67.30.zip`
- **Parent archive:** `HelioRise_v2.9.67.29.zip`
- **Parent SHA-256:** `78c2e8c2562dbf8d706b2e6d254c5e7fd630ccae1be5c2fd26b22ffb2e083bd5`
- **Baseline audited against:** `SolarPV_v2_9_59.zip` (`157` UI endpoints / `295` buttons)
- **Status:** `CHECKPOINT` (all 11 UI regressions from `SolarPV_v2_9_59.zip` restored additively with zero removals, mapping & training metrics verified wired end-to-end; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### UI Regression Audit (`SolarPV_v2_9_59.zip` vs `HelioRise_v2.9.67.29.zip`) & Additive Fixes (`2.9.67.30`)

#### `HR-30-MAP-01` — Review Mapping & Inspector Regressions Restored (Additive Only)
- **Findings vs `v2.9.59`:** Main Review Map lacked the `Issues: On / Off` toggle, live click-to-read native CRS + WGS84 coordinates (`/api/v1/runs/{id}/tiles/{asset_id}/coordinates`), `+ Missed Training` (`/api/v1/detect/{id}/reviewed-missed-issues`), `Server Undo` (`/api/v1/detections/{id}/undo`), and `Compare Issue Patterns with VLM` (`/api/v1/detect/{id}/vlm-patterns`). Also `CanvasAnnotatorView` and `LabelInspectorView` accidentally collided on `insp.showBoxes`/`insp.showNames`.
- **Change & rationale:** Added all five Review controls without removing or replacing any existing button, and isolated `ann.showBoxes/ann.showNames` from `insp.showBoxes/insp.showNames`.

#### `HR-30-TRN-01` — Training Lifecycle, Metrics Wiring & Run Comparison Regressions Restored (Additive Only)
- **Findings vs `v2.9.59`:** `TrainSetupView`'s `Resume` button checked `jobStatus === "Paused"` even though `/api/v1/jobs/{id}/status` keeps `status="running"` and sets `phase="paused"`/`"pause_requested"`, causing Resume to fail after 3.5 s; `TrainSetupView` lost `activeJobId` on reload and lacked a `Metrics →` shortcut; `TrainWorkspace` lacked `LIVE` badges on Standard/Sequential Metrics tabs; `MetricsView` lacked `Epoch CSV`, `Copy Link`, and `Clear All` history; and `AiWorkspace` lacked the `Compare Selected Runs` (`/api/v1/train/ai/experiments/compare`) UI.
- **Change & rationale:** Fixed Pause/Resume phase detection (`isPausedState`), added live-job auto-reattach on reload, wired `Metrics →` + `LIVE` tab badges, added `Epoch CSV` / `Copy Link` / `Clear All`, and added the ranked **Compare Selected Runs** panel in `AiWorkspace`.

#### `HR-30-PAR-01` — Persistent AI/VLM Chat History, Make Dataset Handoff & Hosted Files Restored (Additive Only)
- **Change & rationale:** Added automatic conversation history hydration (`/api/v1/train/ai/conversation/{id}`, `/api/v1/vlm/conversation/{id}`) + VLM `Clear` (`/clear`), MCP `Copy install command`, `MakeDatasetView` `Use in Train →` handoff, and `RuntimeDockerView` `Hosted Workspace Files` (`/api/v1/hosted/files`).

---

## Release `2.9.67.29` — 2026-12-20 (Standard & Sequential Training Metrics Wiring Audit & Bold Visual Overhaul)

- **Delivered archive:** `HelioRise_v2.9.67.29.zip`
- **Parent archive:** `HelioRise_v2.9.67.28.zip`
- **Parent SHA-256:** `8578e4ee4f9ee3178ebe81131f9e83a65ee5f0e7dccd73d2364e405f8b996536`
- **Status:** `CHECKPOINT` (Standard & Sequential Metrics wiring defects fixed and bold epoch table, value-annotated charts, Sequential Stage View, and interactive class-filtered mAP implemented & verified; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.29`)

#### `HR-29-MV-01` — Fix Standard vs. Sequential Metrics Wiring & Stage Auto-Follow Defects (High)
- **Root causes found during wiring audit:**
  1. `TrainWorkspace` rendered `MetricsView` without a `key` per mode, and `MetricsView` used shared `metrics.selectedRunName` / `metrics.hideZero` keys for both Standard and Sequential—allowing a Standard run to remain visible on the Sequential page.
  2. `/api/v1/train/live-metrics` polling auto-selected any active run regardless of whether `live.metrics.is_sequential` matched `mode`.
  3. Sequential mode's default `stageIdx === -1` merged cumulative epochs across stages instead of auto-following the active/latest stage's native `Epoch 1..N`, and switching stages triggered redundant `/api/v1/train/metrics` fetches despite all `stages[]` already being loaded.
  4. `normalizeEpochRows()` dropped `time`, `train/dfl_loss`, `val/cls_loss`, `val/dfl_loss`, and `recall` was omitted from the Validation Quality chart.
- **Change & rationale:** Keyed `MetricsView` by `metrics-${subTab}`, scoped persisted keys to `metrics.std.*` / `metrics.seq.*`, gated live-metrics auto-selection on `liveIsSeq === isSeq`, cached `metricsDoc` in state for instant stage switching, and parsed all 12 epoch columns.

#### `HR-29-MV-02` — Bold Metrics UI Elements Across Both Standard & Sequential (High)
- **Change & rationale:** Added **SEQUENTIAL STAGE VIEW** (stage dropdown, `Auto-follow Active`, native `Epoch 1..N`, `S1..SN` pills, `Stage Summary` comparison table), live run path & `• LIVE batch` telemetry readout, scrollable **EPOCH METRICS · LIVE UPDATES** table above the charts, 6-series **TRAINING / VALIDATION LOSS** and 4-series **VALIDATION QUALITY** charts with live value pills + right-side endpoint labels + interactive hover crosshair tooltip, and **CLASSWISE ACCURACY LOG & CLASS-FILTERED MAP** with per-class checkboxes, dynamic 4 KPI cards (`SELECTED MAP@50`, `SELECTED MAP@50–95`, `SELECTED PRECISION`, `SELECTED RECALL`), `Classes with instances / All evaluated / Clear / Export CSV`, sort dropdown, `IMAGES` column, and color progress bars—retaining every existing Run ZIP, Train Log, Accuracy Log, Share, Delete, and Prune control.

---

## Release `2.9.67.28` — 2026-12-20 (Run Comparison Documentation, Universal Settings Persistence & Sync, Full-App Efficiency & HR-P1 Gate Diagnostics)

- **Delivered archive:** `HelioRise_v2.9.67.28.zip`
- **Parent archive:** `HelioRise_v2.9.67.27.zip`
- **Parent SHA-256:** `39bde847547a0792e67fdec96c9d114016fa795456638819d7084d0691e6f075`
- **Status:** `CHECKPOINT` (75+ UI settings persisted & synced across all pages, `TrainSetupView` `techFilter` TDZ crash fixed & guarded, SQLite/UI efficiency applied, and HR-P1 homography gate diagnostics + tests added; M1 real-image flight validation and Priorities P1–P4 on Windows GPU remain open)

### How Comparison Between Two Runs Works
1. **Training Run Comparison (`POST /api/v1/train/ai/experiments/compare` → `thermoai/ai_training.py:compare_validation_runs`):** Compares `2` to `12` completed training jobs launched from a saved AI experiment plan. Every compared job must share the exact same `dataset_fingerprint`, have `validation_image_count >= 1`, and have a verified `best.pt` (`model_id`, `model_path`, `model_sha256`). Runs are ranked descending by `(mAP50-95, mAP50, precision, recall)`, returning `ranking` and `recommended_candidate` (`deployment_allowed: false` so model promotion requires explicit approval).
2. **VLM A/B Model Comparison (`POST /api/v1/vlm/compare` → `thermoai/vlm_service.py`):** Evaluates two VLM model tags (e.g., `qwen3-vl:8b-instruct` vs `qwen3-vl:32b-instruct`) model-first (avoiding VRAM thrash) on the same detection crops and reports `avg_latency_ms`, `bbox_2d_emission_rate`, `human_qa_agreement`, and `inter_model_agreement_count`.

### Engineering Records (`2.9.67.28`)

#### `HR-28-UI-01` — Fix `TrainSetupView` `techFilter` TDZ Crash & Add Permanent 110-Function TDZ Static Guard (Critical)
- **Root cause:** In `v2.9.67.27`, `useEffect(() => { setScanData(null); }, [..., techFilter, ...])` appeared on L12143 before `const [techFilter, setTechFilter]` on L12156, triggering a `ReferenceError` TDZ crash on mount.
- **Change & rationale:** Moved `techFilter` declaration above the effect and added `test_zero_temporal_dead_zone_bugs_across_all_react_components` scanning every React component in `thermoai/web/index.html`.

#### `HR-28-SYNC-01` — Universal Reload-Safe Settings Persistence & Live Cross-Page Sync (High)
- **Change & rationale:** Implemented `usePersistedState(key, fallback)`, `_uiStateListeners`, `hydrateServerUiStateValues()`, and cross-tab `window.addEventListener("storage", ...)` in `thermoai/web/index.html`; migrated 75+ settings across all workspace pages (`MakeDatasetView`, `LabelInspectorView`, `DetectPage`, `ReviewPage`, `TrainVlmWorkspace`, `VlmFinetuneView`, `VlmEvalRunsView`, `VlmDeployView`, `TrainSetupView`, `MetricsView`, `NegativeSamplesView`, `ExportOnnxView`, `AiVlmSidebar`, `App`) to `usePersistedState`; and wired `TrainingParamsView` (`saveTrainField`, `applyPreset`, `resetDefaults`) and `SchemaSettingsView` (`saveField`) to `publishServerSettings()` + `saveLocal()` so Settings, Parameters, Detect, Train, and Make Dataset stay synchronized across reloads and tabs.

#### `HR-28-PERF-01` — Full-App Local Efficiency Without Regressions (High)
- **Change & rationale:** Added SQLite `PRAGMA temp_store=MEMORY` and `PRAGMA cache_size=-16384` (16 MiB page cache) in `thermoai/store.py`; passed `isActiveTab` to `DetectPage` to pause hidden-tab batch polling; and memoized VLM status & comparison JSON strings (`cmpResultText`, `vlmStatusText`) with `useMemo`.

#### `HR-28-P1-01` — HR-P1 Raw-Frame Registration Geometric Failure Diagnostics & Regression Fixtures (In Progress)
- **Change & rationale:** Enhanced `_estimate_homography_from_pairs()` in `thermoai/plugins/raw_frame_registration.py` to emit exact `failed_checks` diagnostics (`inliers`, `inlier_ratio`, `median_reproj_px`, `hull_coverage`, `spread_x`, `spread_y`) without relaxing any quality threshold, and added deterministic valid, 1D-collinear repetitive-grid, and low-coverage corner regression tests in `tests/test_v2_9_67_28_persistence_sync_perf_and_hr_p1.py`.

---

## Release `2.9.67.27` — 2026-12-20 (Scrollable Log Windows, Include Grayscale Mirrors Toggle & Local Lag Reduction)

- **Delivered archive:** `HelioRise_v2.9.67.27.zip`
- **Parent archive:** `HelioRise_v2.9.67.26.zip`
- **Parent SHA-256:** `c31a51740162abf8563c42388379a18df36154cd2f7a8a8b18358ba2aa62beb3`
- **Status:** `CHECKPOINT` (all 10 missing static CSS height/max-height classes + `<pre>` scrollbars fixed, leak-free `include_grayscale_mirrors` toggle wired end-to-end, and local backend/UI scanning & polling lag resolved; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.27`)

#### `HR-27-UI-01` — Make All Log & JSON Windows Scrollable (High)
- **Reproduction:** Screenshot `image_383540.png` showed `TrainSetupView`'s `scanData` JSON `<pre>` growing past the viewport bottom and right edge without vertical or horizontal scrollbars.
- **Root cause:** `thermoai/web/index.html` bundles a pre-compiled static Tailwind `<style>` block; ten height/max-height classes added later (`h-[180px]`, `h-[460px]`, `max-h-32`, `max-h-44`, `max-h-56`, `max-h-64`, `max-h-[230px]`, `max-h-[62vh]`, `max-h-[90vh]`, `min-h-screen`) were completely absent from `<style>`, and `Panel` `<section>` lacked `min-w-0`.
- **Change & rationale:** Injected all 10 missing utility classes into `<style>`, enforced `max-width: 100%; overflow: auto !important; overscroll-behavior: contain; scrollbar-gutter: stable` + styled 8px scrollbars on `<pre>` log windows, and added `min-w-0` to `Panel`.

#### `HR-27-GS-01` — Add Leak-Free `Include Grayscale Mirrors (gray scale/)` Toggle to Training Data (High)
- **Change & rationale:** Added `include_grayscale_mirrors: bool = False` across `PrepareDatasetRequest`, `TrainRequest`, `prepare_virtual_dataset()`, `run_production_training_preflight()`, `/api/v1/train/prepare`, `/api/v1/train/preflight`, `training_job_runner.py`, and `TrainSetupView` (**Include Grayscale Mirrors (`gray scale/`) in training data** switch). Grayscale mirrors are kept strictly aligned with the training split (never leaking a validation holdout site or image into training across `testing_dataset`, `source_folder`, or `image` splits).

#### `HR-27-PERF-01` — Eliminate Local Scanning & UI Lag Without Regressions (High)
- **Root causes identified:**
  1. `thermoai/training.py` hashed 100% of validation images single-threaded unconditionally (`val_shas = {_hash_image_file(vp): ...}`) even when zero training images matched those byte sizes.
  2. `_inspect_training_image_modes()` opened every PNG sequentially via Pillow.
  3. `_is_issue_geojson()` in `thermoai/dataset_builder.py` ran full `json.loads()` on multi-MB Master GeoJSONs during directory walks.
  4. `TrainSetupView` re-ran `JSON.stringify(scanData, null, 2)` on every keypress, `saveLocal()` fired redundant `PUT /api/v1/ui-state` calls for unchanged primitives, hidden tabs (`MetricsView`, `TrainSetupView`, `TrainVlmWorkspace`) kept polling in the background, and `api.py` served 1.4 MB HTML + large JSON payloads uncompressed.
- **Change & rationale:** Switched SHA-256 leak checking to size-first intersection + parallel `@lru_cache(maxsize=65536)` hashing (`0` file reads when byte sizes don't overlap); added 26-byte PNG IHDR fast header mode inspection + parallel scanning; added 4 KB fast peek in `_is_issue_geojson()`; enabled `GZipMiddleware(minimum_size=2048)` in `api.py`; memoized `scanDataText` with `useMemo` and auto-invalidated stale `scanData` on config change; paused hidden/background-tab polling via `isActiveTab` & `document.hidden`; and skipped no-op writes in `saveLocal()`.

---

## Release `2.9.67.26` — 2026-12-20 (In-Bounds GeoJSON Dedup, Master GeoJSON UI & Grayscale Mirror Guards)

- **Delivered archive:** `HelioRise_v2.9.67.26.zip`
- **Parent archive:** `HelioRise_v2.9.67.25.zip`
- **Parent SHA-256:** `9741d0cfe174c578607f8783e0f93ad8ede62d3519ce6614424921a7c26fd4b2`
- **Status:** `CHECKPOINT` (in-bounds GeoJSON deduplication, Master GeoJSON Make Data UI + empty-block skip, undeclared `setUserTouchedTrainTile` fix, and co-located grayscale mirror duplicate guards verified in sandbox; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.26`)

#### `HR-26-MD-01` — In-Bounds GeoJSON Deduplication & Same-Named Orthomosaic Disambiguation (High)
- **Expected behavior:** Two different orthomosaics sharing the same filename (e.g., `Orthomosaic.tif`) with different GeoJSONs must both build without false duplicate errors. A single Master GeoJSON covering multiple orthomosaics must ignore out-of-bounds defects, use only in-bounds defects per orthomosaic, and cleanly skip blocks containing zero defects.
- **Root cause:** `build_dataset_from_geojson()` rejected any existing `final_dir` solely by `tif.stem` (`FileExistsError`), had no in-bounds GeoJSON content fingerprint (`in_bounds_geojson_sha256`), and raised `DatasetBuildError` when a Master GeoJSON block contained zero in-bounds features.
- **Change & rationale:** Added `_compute_in_bounds_geojson_sha256()` (canonical rounded world-coordinate hash), `_read_existing_dataset_manifest()`, and `_build_unique_dataset_name()` in `thermoai/dataset_builder.py`; stamped `issue_geojson_sha256`, `in_bounds_geojson_sha256`, and `skipped_outside_raster` into `export_manifest.json`; added `allow_empty_in_bounds` and thread-safe `duplicate_geojson_registry` skipping true duplicate in-bounds GeoJSON defect sets; and pre-disambiguated colliding `dataset_name`s inside `build_datasets_from_folder()`.

#### `HR-26-UI-01` — Master GeoJSON Field in Make Dataset Batch Folder UI & `setUserTouchedTrainTile` Fix (High)
- **Change & rationale:** Exposed the existing `folderMasterGeojson` state in `MakeDatasetView` (`#mdMasterGeo` input + Browse button) when `mode === "folder"`, and fixed the undeclared `setUserTouchedTrainTile(true)` call (`ReferenceError` when changing Tile Profile) to `setUserTouchedTiling(true)`.

#### `HR-26-GS-01` — Grayscale Mirror Metadata & Co-Located Duplicate Guard (Medium)
- **Finding:** `gray scale/` exclusion in `training.py` (`EXCLUDED_DIRS`) is intentional so training on `Datasets/` does not double-count mirrors while selecting `Datasets/gray scale/` directly trains on grayscale. However, a mirror placed directly beside its color source (e.g., `Datasets/poly/site_a_dataset_gray`) had no metadata marker and could collide with byte-identical already-grayscale source tiles across train/val.
- **Change & rationale:** Stamped `is_grayscale_mirror: true` and `mirror_source_dataset` in `_rewrite_yaml()` and `_rewrite_manifest()` (`thermoai/grayscale_dataset.py`), updated `discover_dataset_yamls()` (`thermoai/training.py`) to skip co-located mirrors only when their color source is also discovered under a non-grayscale root, and clarified the SHA-256 leakage hint.

---

## Release `2.9.67.25` — 2026-12-20 (Line-by-Line UI & Crash-Vector Hardening)

- **Delivered archive:** `HelioRise_v2.9.67.25.zip`
- **Parent archive:** `HelioRise_v2.9.67.24.zip`
- **Parent SHA-256:** `a72d86a231d28d1a561769b584c6c73d4b0377243aa330152b207245c4969259`
- **Status:** `CHECKPOINT` (line-by-line audit of all 14,800+ JS lines across 110 functions + startup/dataset modules completed and hardened; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open on local workstation)

### Engineering Records (`2.9.67.25`)

#### `HR-25-UI-01` — 4-Zone `PanelErrorBoundary` Isolation with `resetKey` Auto-Recovery (High)
- **Expected behavior:** Any render error in a workspace tab, modal dialog, sidebar, or corrupted cached preference must remain isolated with 1-click **Retry** and **Reset UI Cache**, and automatically clear when the operator switches sub-tabs or closes the modal/sidebar.
- **Change & rationale:** Wrapped root `<App />`, every open workspace tab (`resetKey: tab.id + ':' + tab.subTab`), `AiVlmSidebar` (`resetKey: sidebarOpen + ':' + currentPage`), and the 6-modal dialog group in `PanelErrorBoundary`, adding `componentDidUpdate(prevProps)` auto-reset and `clearCachedUiPreferences()` (preserving `tpai.hosted_token`).

#### `HR-25-UI-02` — Safe `hasLocal()` / Type-Coercing `loadLocal()` & Removal of Raw `solarpv.*` `localStorage` Calls (High)
- **Root cause:** Five component sites called raw `localStorage.getItem("solarpv.*")` outside `try/catch` (wrong key prefix vs `tpai.` and vulnerable to browser storage `SecurityError`), and `loadLocal()` returned uncoerced JSON values capable of crashing `.trim()` / `.toFixed()` callers.
- **Change & rationale:** Added `hasLocal(key)` and `coerceLocalType(val, fallback)` inside `loadLocal()`, plus non-array object validation on `/api/v1/ui-state` hydration.

#### `HR-25-UI-03` — Line-by-Line String, Array, JSX-Child, Port & Error-Handler Hardening Across All 110 JS Functions (High)
- **Findings resolved during line-by-line pass (`L1`–`L14,800`):**
  1. Replaced every `(x || []).map/filter/find/slice/length` non-array fallback across `loadInferenceJobForReview`, `NativeTileModal`, `LabelInspectorView`, `DetectPage`, `ReviewPage`, `RuntimeDockerView`, `VlmRagView`, `TrainSetupView`, `MetricsView`, and `TrainingParamsView` with `asArray(...)` (`0` remaining `(x || [])` hazards).
  2. Guarded nullable/numeric string methods (`String(selectedBox?.id ?? "").startsWith("man-")`, `Boolean(activeJobId)` crop fetch guard preventing `/api/v1/detect/null/...`, `String(d.id ?? "").toLowerCase()` & `String(d.class_name ?? "").toLowerCase()` in Review search, `String(p.name/id ?? "")` in Projects filter, `String(c.name ?? "")` in Annotate class search, `String(it.image / fl.image / zip_path ?? "").split(...)` in Label Inspector & ONNX Export).
  3. Wrapped dynamic JSX children and `notify()` toast messages (`connStatus`, `pa.title/summary/status`, `r.error`, `r.status_message`, `fl.reason`, `s.summary`, `ep.summary`, `verdict_summary`, `statusMsg`, `st?.error`) in `toText(...)` to prevent React Error #31 (`Objects are not valid as a React child`).
  4. Fixed hardcoded `http://127.0.0.1:8000` cURL generator in `EndpointsCatalogView` to use `window.location.origin` (fallback `http://127.0.0.1:8765`), extracted JSON error `detail` in `uploadChatAttachment()`, guarded `liveBanner.batch.losses` against array/null values, and converted every bare `e.message` in `.catch(...)` handlers to optional-chained `e?.message`.
  5. Updated `docs/AUDIT_COVERAGE.tsv` to record `reviewed_v2.9.67.25` for the line-audited modules.

---

## Release `2.9.67.24` — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.24.zip`
- **Parent archive:** `HelioRise_v2.9.67.23.zip`
- **Parent SHA-256:** `d6b36fea809f61714998ae7f678945242a5f6859de369f196f8a51727d47c4c0`
- **Status:** `CHECKPOINT` (AI/VLM top-bar blank-screen crash fixed, Make Data ↔ Training parallel execution unlocked, local desktop post-build `.zip` skipped, and multi-GB tiling I/O accelerated; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.24`)

#### `HR-24-UI-01` — Fix `AiVlmSidebar` React Hooks Order Crash & Add `PanelErrorBoundary` (Critical)
- **Expected behavior:** Clicking **AI / VLM** in the top bar toggles the right-hand **AI Advisor / VLM Review** sidebar smoothly from any workspace tab without unmounting the UI.
- **Reproduction:** Clicking **AI / VLM** in `v2.9.67.23` immediately replaced the entire `#root` view with a blank dark `#0b1120` screen.
- **Root cause:** Inside `AiVlmSidebar` (`thermoai/web/index.html`), `const watchAction = useActionJobs(notify);` (2 hooks) and `const acting = import_react.useRef(new Set());` (1 hook) were placed **after** `if (!open) return null;`. On initial mount (`open=false`), `AiVlmSidebar` executed 11 hooks and returned `null`; on click (`open=true`), it executed 14 hooks, causing React 19 to throw `Error: Rendered more hooks than during the previous render` and unmount the root tree.
- **Affected paths:** `thermoai/web/index.html`, `tests/test_ui_hooks_and_makedata_parallel.py`.
- **Change & rationale:** Moved `useActionJobs(notify)` and `useRef(new Set())` above `if (!open) return null;`, wrapped `AiVlmSidebar` in a `PanelErrorBoundary` class component with inline **Retry / Close** recovery, and added an automated static AST/lexer guard verifying zero React components or custom hooks across the 50+ functions in `web/index.html` call hooks after an early return.
- **Rollback:** Revert `thermoai/web/index.html` to `HelioRise_v2.9.67.23.zip` (not recommended due to crash).

#### `HR-24-MD-01` — Full Parallel Execution of Make Data Alongside Training & Inference (High)
- **Change & rationale:** Removed reciprocal `HTTP 409` / `DatasetJobBusy` blocks between `dataset` and `training` across `thermoai/api.py`, `thermoai/dataset_jobs.py`, and `thermoai/routes/dataset_build.py`, while applying a polite `<=4` CPU thread cap during active GPU Training or Inference runs.

#### `HR-24-MD-02` — Skip Local Desktop Post-Build `.zip` Compression & Accelerate Multi-GB Tiling I/O (High)
- **Change & rationale:** Skipped post-build `cache/dataset_exports/dataset_<id>.zip` compression on local desktop sessions (`self.allowed_root is None`); replaced full-file `sha256_file` on `>64 MiB` GeoTIFFs with `<5 ms` sampled SHA-256 (`_fast_orthomosaic_digest`); cached `_load_geojson()`; made `_build_raster_valid_interior_mask()` lazy, single-pass, and corner-probed; added thread-local Rasterio window readers + OpenCV PNG encoding + fast `IHDR`/`IEND` validation; and updated the Make Dataset button to display live phase/tile progress instead of `"Submitting…"`.

---

## Release `2.9.67.23` — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.23.zip`
- **Parent archive:** `HelioRise_v2.9.67.22.zip`
- **Parent SHA-256:** `5775a6a6f8e7cab5be979d346ac78259e39fa560d8506607445fd4183cfa8595`
- **Status:** `CHECKPOINT` (WS14 `mcp 1.30.0` / `pydantic 2.10.6` conflict and all sibling cross-extra upgrade/remediation traps resolved and verified in sandbox; Windows workstation startup confirmation and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.23`)

#### `HR-23-DEP-01` — Cross-Extra Shared Floor Alignment (`pydantic`, `PyJWT`, `anyio`, `httpx`) (High)
- **Expected behavior:** Upgrading HelioRise inside an existing persistent `venv` where `mcp>=1.30.0,<2` (or `runtime`/`test` extras) is present must upgrade all shared transitive packages to versions compatible with every HelioRise component.
- **Reproduction:** On WS14, `HelioRise_v2.9.67.22` passed the `llamafactory`/`gradio` filter, installed `drone-thermoai-engine-2.9.67.22`, and failed `deployment_preflight.py --pip-check-only` at `Launch_Solar_PV_Thermography_Detection_App.bat:167` with: `mcp 1.30.0 has requirement pydantic<3.0.0,>=2.11.0; python_version < "3.14", but you have pydantic 2.10.6.`
- **Root cause:** `[project].dependencies` in `pyproject.toml` declared `"pydantic>=2.6,<3"` and `"PyJWT>=2.8,<3"` (and omitted `"anyio>=4.5,<5"`), so `pip install --upgrade` (default `only-if-needed`) kept `pydantic 2.10.6` while `mcp 1.30.0` required `pydantic>=2.11.0,<3.0.0`, `pyjwt>=2.15.0`, `anyio>=4.5`, and `httpx>=0.27.1`. Furthermore, `Launch_Solar_PV_Thermography_Detection_App.bat:194` and `Install_MCP_Components.bat:66` had a `--no-deps` fallback (`pip install --force-reinstall --no-deps "mcp>=1.28,<2"`) capable of installing `mcp 1.30.0` without upgrading `pydantic`.
- **Affected paths:** `pyproject.toml`, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_MCP_Components.bat`, `install_torch.py`.
- **Change & rationale:** Raised `[project].dependencies` floors to `pydantic>=2.11.0,<3`, `PyJWT>=2.15.0,<3`, and `anyio>=4.5,<5` (and `httpx>=0.27.1,<1` in `test`/`runtime`); eliminated `--no-deps` from MCP installation paths; updated MCP version probes to `>=1.30.0,<2` plus full `importlib.metadata.requires('mcp')` specifier verification; and bumped `RUNTIME_DEPS_REV=9` so cached v8 markers re-validate cleanly.
- **Rollback:** Revert to `HelioRise_v2.9.67.22.zip`.

#### `HR-23-DEP-02` — Co-Installed Extra Unification, Scoped `--extras`, and `--heal` Auto-Remediation (High)
- **Expected behavior:** Step `[4/6]` must solve core runtime (`raster,image,%ORT_EXTRA%`) together with already-installed optional extras (`mcp`, `vector`), repair any stale transitive requirements on installed HelioRise packages automatically, and never abort core server startup over unrequested optional extras before `:auto_*` stages run.
- **Affected paths:** `thermoai/deployment.py`, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_*.bat`, `tests/test_pip_consistency_and_vlm_isolation.py`.
- **Change & rationale:** `Launch_Solar_PV_Thermography_Detection_App.bat` now dynamically includes already-installed `mcp` and `vector` extras in `RUNTIME_EXTRAS`; `thermoai/deployment.py` adds `--extras` blocking-closure scoping (`CORE_RUNTIME_EXTRAS` default for `run_preflight`) and `--heal` PEP 508 requirement extraction/remediation (`extract_pip_conflict_remediations`), wired across all seven `.bat` scripts.
- **Evidence:** `tests/test_pip_consistency_and_vlm_isolation.py` (`6/6` guard tests PASS) + `44` total verification checks PASS (`0` failed).
- **Next action:** Run `Launch_Solar_PV_Thermography_Detection_App.bat` from `HelioRise_v2.9.67.23.zip` on WS14 to confirm `pydantic` upgrades to `>=2.11.0` and server starts cleanly, then continue Priority 1 (`HR-P1`: M1 raw-frame registration rejected indices `0, 799, 899, 1099`).

---

## Release `2.9.67.22` — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.22.zip`
- **Parent archive:** `HelioRise_v2.9.67.22-verification.zip`
- **Parent SHA-256:** `8434d590a2f202020ff23977bd93d535342ff9001b573498a48b2bc11c47ce32`
- **Source revision:** `codex/solar-pv-2.9.67.22` (`395db2d`)
- **Status:** `CHECKPOINT` (scoped dependency fix, VLM LoRA isolation, and single-ZIP collation verified in sandbox; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open on local workstation)

### Desired User Outcome & Requirement Checklist
- [x] **HR-22-DEP-01:** Resolve `Launch_Solar_PV_Thermography_Detection_App.bat` startup failure (`:installfail`) reported in `runtime_dependencies_install.log` when `llamafactory 0.9.3` (`numpy<2.0.0`) and `gradio 5.31.0` (`pillow<12.0,>=8.0`) coexist in the shared `venv` alongside HelioRise's `numpy 2.2.6` and `Pillow 12.3.0`.
- [x] **HR-22-DEP-02:** Prevent future `Install_VLM_LoRA_Components.bat` or in-app VLM LoRA installs from downgrading `numpy`/`Pillow` inside HelioRise's primary `%INSTALL_DIR%\venv`.
- [x] **HR-22-COL-01:** Collate `Gemini_Carbon_Prompt.md`, `HelioRise_Pending.md`, and all six required root tracking files into a single clean versioned ZIP (`HelioRise_v2.9.67.22.zip`, with checkpoint suffixes removed everywhere per user directive) so no extra files need to be uploaded on subsequent turns.
- [ ] **HR-P1..P4:** HelioRise pending priorities from `docs/HelioRise_Pending.md` (M1 raw-frame registration rejected indices `0, 799, 899, 1099`; real detector remapping/coordinate persistence; Windows Rasterio native diagnostic & GPU run validation; supervision mask & VLM/Advisor benchmarking).

### Engineering Records

#### `HR-22-DEP-01` — Scoped Runtime `pip check` in Launcher, Component Installers & Preflight (High)
- **Expected behavior:** `Launch_Solar_PV_Thermography_Detection_App.bat` and `Install_*.bat` must fail closed if `drone-thermoai-engine` or any direct/transitive HelioRise dependency has a broken requirement, while not aborting startup over unrelated third-party metadata pins (`llamafactory`, `gradio`) present in an existing workstation `venv`.
- **Reproduction:** `runtime_dependencies_install.log` on WS14 showed `pip install --upgrade "%APP_DIR%[raster,image,cuda]"` succeeded (`Successfully installed drone-thermoai-engine-2.9.67.22`), after which unscoped `"%PYTHON%" -m pip check` at `Launch_Solar_PV_Thermography_Detection_App.bat:167` (and `:158`, `:224`) exited `1` due to `llamafactory 0.9.3` (`numpy<2.0.0` vs `2.2.6`) and `gradio 5.31.0` (`pillow<12.0` vs `12.3.0`), jumping to `:installfail`.
- **Root cause:** Raw `python -m pip check` validates every distribution in `site-packages` globally rather than scoping to `drone-thermoai-engine` and its dependency closure.
- **Affected paths:** `thermoai/deployment.py`, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_Advanced_Localization_Components.bat`, `Install_MCP_Components.bat`, `Install_Module_Vector_Components.bat`, `Install_ONNX_CUDA_Components.bat`, `Install_ONNX_DirectML_Components.bat`, `Install_Training_Components.bat`, `tests/test_pip_consistency_and_vlm_isolation.py`.
- **Change & rationale:** Added PEP 503/508 transitive dependency closure resolution (`heliorise_managed_distributions`, including a pure-stdlib TOML fallback for Python 3.10 environments without `tomli`), deterministic conflict evaluation (`evaluate_pip_check_output`, `check_pip_consistency`), and `--pip-check-only` CLI mode to `thermoai/deployment.py`. Wired all seven `.bat` scripts and `run_preflight()` to use this scoped check. Unparseable lines or conflicts involving any HelioRise-managed package still fail closed (`rc=1`).
- **Evidence:** `tests/test_pip_consistency_and_vlm_isolation.py` (`4/4` guard tests PASS) + `subprocess::deployment_preflight.py --pip-check-only` (`rc=0`).
- **Risk & rollback:** Low risk; revert `thermoai/deployment.py` and `.bat` call sites to `HelioRise_v2.9.67.22-verification.zip` if strict whole-venv `pip check` is desired on a clean single-purpose venv.

#### `HR-22-DEP-02` — Sidecar Virtual Environment (`venv_vlm_lora`) for VLM LoRA Fine-Tuning (Medium)
- **Expected behavior:** Installing LLaMA-Factory (`llamafactory`, `gradio`) for optional Qwen3-VL LoRA fine-tuning must not downgrade `numpy` (`<2.0`) or `Pillow` (`<12.0`) in `%INSTALL_DIR%\venv`.
- **Affected paths:** `Install_VLM_LoRA_Components.bat`, `Install_Application_Source.ps1`, `thermoai/vlm_trainer.py`.
- **Change & rationale:** Updated `Install_VLM_LoRA_Components.bat` and `VLMTrainerService.install_lora_dependencies()` to provision `%INSTALL_DIR%\venv_vlm_lora` (`app_home / "venv_vlm_lora"`), updated `resolve_lora_trainer_command()` to search `venv_vlm_lora` first while retaining fallback lookup in the active `venv`/`PATH`, and excluded `venv_vlm_lora` from `Install_Application_Source.ps1` source-tree copies.
- **Rollback:** Remove `%INSTALL_DIR%\venv_vlm_lora` and restore `Install_VLM_LoRA_Components.bat` / `thermoai/vlm_trainer.py` from `HelioRise_v2.9.67.22-verification.zip`.

#### `HR-22-COL-01` — Single-ZIP Collation & Clean Version Naming (Low)
- **Change & rationale:** Promoted `HelioRise_v2.9.67.22/*` to archive root, collated `docs/Gemini_Carbon_Prompt.md` and `docs/HelioRise_Pending.md`, removed checkpoint suffixes from the archive name and all project files per user instruction, and generated all six root tracking files (`PROJECT_AUDIT.md`, `PROJECT_STATE.json`, `PENDING_TASKS.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `FILE_MANIFEST.json`).
- **Next action:** Extract `HelioRise_v2.9.67.22.zip` on WS14, run `Launch_Solar_PV_Thermography_Detection_App.bat` to confirm clean startup past step `[4/6]`, then resume Priority 1 (`HR-P1`: M1 raw-frame registration rejected indices `0, 799, 899, 1099` in `thermoai/plugins/raw_frame_registration.py`).
