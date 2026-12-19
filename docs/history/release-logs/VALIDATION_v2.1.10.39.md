# Validation report — v2.1.10.39

## Automated tests

Command:

```text
PYTHONPATH=. pytest -q tests/test_detection_review_ui.py tests/test_inference_evidence_sidecar.py tests/test_api_workflows.py tests/test_postprocess_store_api.py tests/test_export.py tests/test_job_event_stream.py tests/test_worker_control.py
```

Result:

- **40 passed**
- **0 failed**
- **34 warnings** (FastAPI `on_event` deprecation warnings from app shutdown hooks)

The focused set covers review UI server pagination and explicit all-page exports, run-scoped filtering, compact result summaries, SQLite rehydration, evidence sidecar round-trip and fallback, legacy full-job sidecar restoration, native raster tile rendering/access checks, exports and existing worker/event regressions.

## Static checks

- `python -m compileall -q thermoai tests`: passed.
- `render_ui_html()` generated the page with the native-tile dialog before the inline script: passed.
- `node --check` on rendered browser JavaScript: passed.
- ZIP CRC and SHA-256: to be recorded after archive creation.

## Not run / not verified

- Full pytest suite: deliberately scheduled at `.40` under the requested cadence.
- Native Windows 10/11 clean install, OneDrive, Windows child-process hard-kill and restart acceptance.
- CUDA/DirectML hardware execution and provider numerical parity.
- Large production orthomosaic tile performance and full browser interaction automation.
- Real-site detection accuracy / geospatial acceptance.
- User Testing Data was not accessed.
