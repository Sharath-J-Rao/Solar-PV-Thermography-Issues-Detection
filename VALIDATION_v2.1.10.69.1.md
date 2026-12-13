# Validation report - Solar PV Thermography v2.1.10.69.1

**Source commit tested:** `da9989fda7f7bd229e1a723a87a3fa876df87c13`  
**Base release:** `v2.1.10.69`  
**Scope:** Make Dataset edge/corner clipping, complete-issue labels at internal tile seams, and in-bounds OBB fallback.

## Regression tests

| Environment | Result | Notes |
|---|---|---|
| Ubuntu / Python 3.10 | PASS | 469 passed, 1 skipped |
| Ubuntu / Python 3.12 | PASS | 469 passed, 1 skipped |
| Windows / Python 3.10 | PARTIAL | 463 passed, 4 skipped, 3 failures unrelated to this change |
| Pinned YOLO26-OBB runtime contract | PASS | CI job completed successfully |
| Ruff critical lint | PASS | No lint findings in configured critical modules |
| mypy typed service/configuration gate | FAIL | NumPy type stubs use Python 3.12-only type-statement syntax while the project mypy target is Python 3.10 |

The corner and tile-seam regression tests passed in both Ubuntu suites, including the end-to-end four-corner Make Dataset build.

## Windows failures outside this patch

The Windows run reported three failures in existing tests outside the changed dataset builder logic:

1. `tests/test_installation_persistence_and_live_metrics.py::test_mcp_integration_command_targets_persistent_app_paths` - expected a pip cache path in an installer command string, but the installer command did not contain it.
2. `tests/test_raster_display_parity.py::test_raster_display_profile_cache_invalidates_when_content_changes_with_same_size_and_mtime` - the test expected file identity metadata to change after a same-size replacement; the Windows runner reported unchanged inode/change-time values.
3. `tests/test_training_worker_selection.py::test_training_workers_recognize_explicit_cuda_index_strings` - expected six workers but the existing worker policy returned four.

These failures are recorded, not marked as passed. They are not caused by the Make Dataset corner/seam code in this patch.

## Security and static-analysis jobs

- CodeQL Python: PASS.
- CodeQL GitHub Actions: PASS.
- Security-boundary regression tests: PASS.
- Bandit: FAIL on an existing SHA-1 use in the deterministic dataset-folder suffix helper (`thermoai/dataset_builder.py`, outside this patch's changed functions).
- pip-audit dependency profiles: FAIL because the local project distribution `drone-thermoai-engine 2.1.10.69.1` is not published on PyPI and therefore cannot be resolved/audited as a PyPI package by the configured `--local --strict` step. This is a tooling/configuration limitation; it is not evidence that every dependency is vulnerability-free.

## Package verification

The GitHub Actions package workflow generated `SolarPV_v2.1.10.69.1.zip`. The extracted source archive contains 579 files. ZIP integrity, required-file checks, version metadata, and SHA-256 checksum verification passed.
