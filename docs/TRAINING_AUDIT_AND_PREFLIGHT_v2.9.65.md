# SolarPV v2.9.65 — Master Training Audit, v2.9.63.1 Reconciliation & One-Time Production Training Readiness Report

1. **Base Reconciled:** Merged every verified fix from `SolarPV_V2_9_63_1_Final.zip` onto latest `SolarPV_v2_9_64.zip` while rejecting `2.9.63.1`'s broken `@v7` GitHub Action tags in `.github/workflows/security.yml`.
2. **Three Automatic Supervision Safeguards + Optional Ignore Mask Verified:**
   - `known_classes` folder-union mask -> 0.0 unknown gradient in both `cv3` (one-to-many) and `one2one_cv3` (one-to-one) heads, +/-50 unknown-logit loss invariance.
   - `confirmed_absent_classes` strict negatives -> preserved across `folder_supervision_group_id`, `supervision_manifest.json`, replay `.meta.json`, and `mix_yamls` (`remapped_absent_classes`).
   - Inactive classifier-row freeze -> `_step_epoch` boundary reset + cross-device parameter/optimizer-state/EMA snapshot-restore + `try/finally` step cleanup (0.0 drift under AdamW & SGD+momentum).
   - Optional `incomplete_label_ignore` -> off by default; respects `_effective_ignore_warmup` (`0` on fine-tune, `20%` on scratch, explicit override preserved on resume) and never suppresses `confirmed_absent_classes`.
3. **Fail-Closed Workstation Preflight Gate:** Click **Preflight Gate** in **Train -> Setup & Run** (`POST /api/v1/train/preflight`) on your Windows NVIDIA workstation before starting production training; every run writes `preflight_receipt.json` into `runs/obb/<run_name>/`.
4. **Standalone Inference-Only Hosting & CodeQL Hardening:** Set `SOLARPV_INFERENCE_ONLY=1` (or `docker-compose.inference-only.yml`) to disable all training/dataset-authoring routes and Co-Pilot tools; CodeQL `#138/#140/#141/#143` path sinks hardened.
