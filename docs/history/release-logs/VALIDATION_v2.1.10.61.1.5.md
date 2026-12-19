# Validation — v2.1.10.61.1.5

## Focused regression selection

The combined run covers Origin validation, hosted security, streamed upload/resource safety, upload resumption, proxy configuration, process-tree identity, training/inference worker isolation, COG path validation, raster ingestion and thermal contrast. Command:

`PYTHONPATH=. python -m pytest -q tests/test_annotation_image_overview.py tests/test_hosted_mode.py tests/test_hosted_streaming_body_guard.py tests/test_chunked_upload_resource_safety.py tests/test_run_api_hosted_proxy.py tests/test_process_tree_identity_recheck.py tests/test_training_worker_runtime_isolation.py tests/test_inference_runtime_isolation.py tests/test_cog_security.py tests/test_ingest.py tests/test_thermal_contrast.py`

Result: **57 passed**; 32 expected deprecation/not-georeferenced warnings, no test failures.

## Static/package checks
- `compileall` passed; AST parse passed for **150 Python files**.
- Active package/installer/dataset-builder version markers passed (**10/10**).
- Docker Compose YAML syntax parsed successfully.
- Archive CRC checked.

## Shared-environment limitations
The shared container has no `onnxruntime`; deployment preflight cannot complete ONNX CPU-provider checks. `pip check` also sees an unrelated base-environment conflict: `moviepy 2.2.1` requires Pillow below 12, while Pillow 12.3.0 is installed. These are not modified by this release.
