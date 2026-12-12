# Validation record — v2.1.10.47

- Platform: Windows, Python 3.10.11; CPU-only PyTorch environment.
- Full regression: `python -m pytest -q` — **312 passed, 6 skipped, 116 warnings, 66.28 seconds**.
- Skips: six symlink-related tests; symlink creation was unavailable in the environment.
- Native runtime note: Rasterio emitted Windows fatal exception diagnostic `0xc0000139` traces in test output; pytest nevertheless completed successfully. Validate against a clean supported GDAL/Rasterio installation before hosted deployment.
- `python -m compileall -q thermoai run_api.py run_training_worker.py`: passed.
- `git diff --check`: passed after removing extra EOF blank lines.
- Hardware/site validation: not run. No CUDA device or representative solar-site reference dataset was available.
- Live external integrations: AI provider credentials and MCP client were not available; integration tests use mocks and MCP stdio smoke validation.
