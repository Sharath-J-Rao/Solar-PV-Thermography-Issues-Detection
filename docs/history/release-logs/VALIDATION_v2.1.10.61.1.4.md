# Validation — v2.1.10.61.1.4

## Focused regression run

Command: `PYTHONPATH=. python -m pytest -q tests/test_annotation_image_overview.py tests/test_hosted_mode.py tests/test_hosted_streaming_body_guard.py tests/test_chunked_upload_resource_safety.py tests/test_run_api_hosted_proxy.py tests/test_process_tree_identity_recheck.py tests/test_training_worker_runtime_isolation.py tests/test_inference_runtime_isolation.py`

Result: **42 passed**. The run emits existing FastAPI `on_event` deprecation warnings only.

## Static/package checks

- `compileall` passed for `thermoai`, `run_api.py`, `run_training_worker.py` and `deployment_preflight.py`.
- AST parse passed for **149 Python files**.
- Docker Compose YAML parsed successfully and includes `SOLARPV_TRUSTED_PROXY_IPS`.
- Deployment preflight version check passed for all **10 active package/launcher files** after marker correction.
- ZIP CRC/integrity validation is run after archive creation.

## Environment-limited checks

Deployment preflight remains **not fully green in this shared container**: `onnxruntime` is not installed, so ONNX Runtime import/CPU provider checks cannot pass. The shared environment's `pip check` also reports an unrelated conflict (`moviepy 2.2.1` requires Pillow below 12 while Pillow 12.3.0 is installed). All other reported root/home/tree, Python, writable-directory, disk-space, SQLite and 41-class taxonomy checks passed.

## Not certified here

No RTX 4090 training benchmark, target Windows process/installer acceptance, real HTTPS reverse-proxy deployment, production-sized GeoTIFF upload, multi-node storage or labelled-site precision/recall acceptance was performed.
