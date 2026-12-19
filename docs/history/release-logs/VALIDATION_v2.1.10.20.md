# Validation report — v2.1.10.20

## Static checks completed

- `compileall` and AST parsing passed for all 35 `thermoai/*.py` modules plus `run_api.py` and `run_training_worker.py` using the available container interpreter.
- YAML parsing passed for all four CI/security/CodeQL/Dependabot YAML files.
- TOML parsing passed for `pyproject.toml`; package version is `2.1.10.20`.
- Runtime-facing version markers were reviewed in package metadata, UI, generated dataset header and all four launcher/installer batch files.
- Existing test files were not modified, added or removed.
- The release ZIP central directory and CRC checks passed after packaging.

## Not executed / not claimed

- No pytest or unittest suite was executed, consistent with the current test-last instruction.
- CodeQL, Bandit and pip-audit workflows have been configured but not executed in GitHub Actions in this increment.
- No Windows reparse-point/symlink runtime acceptance was performed; platform-specific verification remains open.
- No application GUI, training, inference, CUDA, ONNX or production workload was run.
- No representative database migration/restore, camera metadata/radiometry, Make Dataset or review-to-training acceptance was run.
- No field detection precision/recall or localization accuracy is claimed.

## Result

Static syntax and metadata checks passed. The code changes and scanner configurations are packaged; target-platform and workflow execution remain outstanding.
