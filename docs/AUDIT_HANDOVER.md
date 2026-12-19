

## 2026-12-19 — v2.9.63 Automatic Global Settings Default Inheritance Across Workspaces
- **Current application version:** `2.9.63`
- **Delivered archive:** `SolarPV_v2_9_63.zip`
- **Audit cycle:** Cycle 30 (3 consecutive verification passes + 59/59 Pydantic v2 schema checks + `run_preflight` passed; zero VLM modifications per user instruction).

## 2026-12-19 — v2.9.63 audit follow-up on release/v2.9.63-webapp-audit

[Component changes, test evidence, outstanding failures and Carbon instructions](SolarPV_Webapp_Audit_and_Carbon_Handover.md)

- Fixed metrics and stage rollups, Label Inspector, OpenAPI, replay inputs, state serialization, raster coverage, batch error reporting, worker heartbeat and strict-negative mask grouping. Warmup patch a20b956.
- Full Linux suite before warmup change: 710 passed, 54 failed, 6 Windows skips. Subsequent focused run: 74 passed. No additional failing IDs compared with initial 95. No GitHub Actions run confirmed.
- Hold production approval. Reconcile each UI assertion, confirm unknown technology remapping, verify inference-only access and run Windows CUDA, live VLM and end-to-end delivery acceptance.
