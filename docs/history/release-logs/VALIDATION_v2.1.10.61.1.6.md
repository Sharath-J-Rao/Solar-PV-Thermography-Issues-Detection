# Validation report — v2.1.10.61.1.6

## Focused regression run

Command:

```bash
PYTHONPATH=. python -m pytest -q \
  tests/test_api_lifespan.py \
  tests/test_annotation_image_overview.py \
  tests/test_hosted_mode.py \
  tests/test_hosted_streaming_body_guard.py \
  tests/test_chunked_upload_resource_safety.py \
  tests/test_run_api_hosted_proxy.py \
  tests/test_process_tree_identity_recheck.py \
  tests/test_training_worker_runtime_isolation.py \
  tests/test_inference_worker_runtime.py \
  tests/test_inference_runtime_isolation.py \
  tests/test_cog_security.py \
  tests/test_ingest.py \
  tests/test_thermal_contrast.py \
  tests/test_raster_display_parity.py \
  tests/test_palette_native_tiles.py \
  tests/test_api_workflows.py \
  tests/test_palette_radiometry.py
```

Result: **106 passed, 2 warnings**. The warnings are Rasterio `NotGeoreferencedWarning` messages from the bounded-window test's synthetic fixture.

## Static/package checks
- `python -m compileall -q thermoai run_api.py run_training_worker.py deployment_preflight.py`: passed.
- AST parsing: 152 Python files parsed successfully.
- Active version marker scan: all 10 configured files contain `2.1.10.61.1.6`.
- `docker-compose.yml` parsed with PyYAML: passed.
- `rg 'on_event\\(' thermoai`: no deprecated FastAPI on-event hook remains.
- Stale `.61.1.5` marker scan over active non-Markdown files: no stale matches.
- ZIP `ZipFile.testzip()`: passed (no corrupt member).

## Deployment preflight
The preflight was executed with a clean temporary app-home. It reported three required failures in this shared audit runtime:
1. `pip_dependency_consistency`: an unrelated globally installed `moviepy 2.2.1` requires `pillow<12`, while the shared environment has Pillow 12.3.0.
2. `import_onnxruntime`: ONNX Runtime is not installed in the shared audit interpreter.
3. `onnx_cpu_provider`: provider availability cannot be checked without ONNX Runtime.

The Windows launcher explicitly installs the project `[raster,image,inference]` extra and verifies the ONNX Runtime import before running deployment preflight. Thus these findings describe the present shared audit interpreter; they do not establish a defect in the launcher's clean virtual-environment install. A clean target-machine preflight remains required.

## Not verified in this environment
- RTX 4090 epoch throughput, VRAM/host-RAM behavior and AMP parity.
- Windows CUDA process spawn, installer, update and uninstall acceptance.
- Real-site thermal defect precision/recall and unseen-site generalization.
- Official MCP host handshake and reconnect interoperability.
- Multi-node upload/storage and production-scale 100 GiB raster acceptance.
