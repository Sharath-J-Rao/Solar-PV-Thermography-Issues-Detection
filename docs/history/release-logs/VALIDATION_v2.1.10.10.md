# Validation report — v2.1.10.10

## Checks completed
- `python -m compileall -q thermoai run_api.py run_training_worker.py`: passed.
- Focused localization tests (`tests/test_advanced_localization.py`): passed (8 tests).
- Full test suite: 81 passed, 2 failed, 3 skipped.
- ZIP archive integrity checked after packaging.

## Remaining test failures (not hidden)
1. `tests/test_settings_persistence.py::test_launcher_reuses_folder_after_first_selection_and_has_version_scope` asserts an obsolete inline launcher implementation. The current launcher delegates saved-path validation to `Resolve_Application_Folder.ps1`; the old test expects direct, unvalidated `set /p` loading and old console messages. The production resolver was retained rather than reintroducing an unsafe path override.
2. `tests/test_yolo26_obb.py::test_generated_model_yaml_persists_until_training_finishes` calls `train()` with a `data.yaml` that the test never creates. The trainer correctly rejects a missing dataset manifest; it must not bypass automatic folder-level supervision or silently fall back to stock YOLO training.

## Skips and warnings
- Three YOLO runtime tests are skipped because the pinned `ultralytics` runtime is not installed in this build environment.
- Two Rasterio `NotGeoreferencedWarning` messages originate from an intentionally ungeoreferenced test fixture.

## Localization validation boundary
- LightGlue/ALIKED and PyCOLMAP are optional and were not installed in this build environment; their real native-library execution is not claimed.
- Synthetic matcher/fallback and strict acceptance-gate tests passed.
- No Windows installation, CUDA execution, representative DJI/FLIR flight registration, ground-control residual analysis, or survey-grade accuracy validation was performed.
- Only a validated direct transform into the CRS-verified orthomosaic is eligible for map coordinates. Relative COLMAP reconstruction is never a geographic anchor.
