# Plug-and-Play Modules & Connectors Source Discovery Map (`v2.11.0.0` / `cp0256`)

**Authoritative Registry:** `thermoai/connectors/registry.py` (`ConnectorRegistry`, `build_default_connector_registry`)  
**Contracts:** `thermoai/connectors/contracts.py` (`IngestConnector`, `DetectorConnector`, `VerifierConnector`, `SpatialEnricherConnector`, `TrainingAdvisorConnector`, `ExportSinkConnector`)  
**API Endpoints:** `thermoai/routes/modules.py` (`GET /api/v1/modules`, `PATCH /api/v1/modules/{module_id}`, `POST /api/v1/modules/{module_id}/health`, `POST /api/v1/modules/webhooks`)  
**Persistence:** `<app_home>/settings.json` (`modules.<id>.enabled`) + `<app_home>/connectors/webhooks.json`

| Registered `module_id` (`registry.py`) | Category / Protocol | Lazy Load | Disposition (`KEEP/FIX/EXTEND/ADD/DEFER`) | Notes for CP255 Workstreams |
| :--- | :--- | :---: | :--- | :--- |
| `yoloe_pass2` | `detector` / `DetectorConnector` | Yes | **KEEP** | Upgraded in `cp0255` (`YOLOE-REC-01..06` with global cross-tile dedup & Recovery Recall). |
| `vlm_auto_review` | `verifier` / `VerifierConnector` | Yes | **EXTEND** | Hardened in `cp0256` (`AUD-06` hierarchy whitelist, `AUD-07` strict technology normalization). |
| `copilot_supervisor` | `training_advisor` / `TrainingAdvisorConnector` | Yes | **KEEP** | Active with rolling RPM/TPM/RPD quotas & real `ai_provider.chat()` wiring. |
| `raw_frame_localization` | `spatial_enricher` / `SpatialEnricherConnector` | Yes | **EXTEND** | Extend in Phase 2 for Option 2 GPS-nearest frame ranking, inverse-homography raw-pixel markers & calibrated radiometry. |
| `qgis_deepness_onnx` | `export_sink` / `ExportSinkConnector` | Yes | **KEEP** | Keep existing ONNX export intact; keep QGIS GeoJSON handback on `thermoai/routes/qgis_plugin.py`. |
| `vlm_lora_studio` | `training_advisor` | Yes | **FIX / EXTEND** | Fixed `AUD-12` Modelfile prompt in `cp0256`; wire shared GPU reservation (`AUD-09`/`AUD-26`) and positive-only multi-site collector (`AUD-01..04`, `AUD-25`) in Phase 1. |
| `mcp_server` | `automation` | Yes | **KEEP** | `DECISION-01` (8 MiB) closed; parent-folder jail & async thread offloading verified. |
| `email_delivery` | `export_sink` / `ExportSinkConnector` | Yes | **KEEP** | On-demand ZIP & OAuth2/SMTP delivery intact. |
| `site_vlm_collector` | `training` / `TrainingAdvisorConnector` | Yes | **ADDED (`cp0257`)** | Live incremental positive-only multi-site Batch-to-VLM collector (`thermoai/vlm_corpus_collector.py`), lazy-loaded & toggleable in `ConnectorRegistry`. |
| `company_website_sink` | `export` / `ExportSinkConnector` | Yes | **ADDED (`cp0274`, OFF by default)** | SSRF-validated HTTPS portal sink (`thermoai/connectors/company_website_sink.py`) with automatic GeoJSON secret redaction & HMAC signing. |
| `vlm_macro_scanner` | `verifier` / `VerifierConnector` | Yes | **ADDED (`cp0278`, HR-98/HR-130)** | 5-class String/Tracker/Combiner-Box Offline VLM Macro Scanner (`thermoai/vlm_macro_scan.py`) with `preview_data_url` approval cards. |
