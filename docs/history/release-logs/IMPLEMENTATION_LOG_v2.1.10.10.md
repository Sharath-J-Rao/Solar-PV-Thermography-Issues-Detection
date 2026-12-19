# Implementation log — v2.1.10.10 — Advanced Image Localization

## Baseline
- Built forward from the v2.1.10.9 Inference Worker / Safe Cancellation package.
- Preserved the existing SIFT matcher, camera-position readers, position-guided local search, overview-to-crop refinement, Option 2 image-primary behavior, 41-class taxonomy, job persistence and worker cancellation.

## File-by-file change log
| File | Change |
|---|---|
| `thermoai/photo_registration.py` | Refactored SIFT matching into reusable correspondence extraction and a shared strict homography validator; added optional ALIKED feature extraction + LightGlue matching; added optional PyCOLMAP two-view geometric correspondence verification; records selected feature engine and fallback chain; validates the target CRS against the orthomosaic CRS; marks a map anchor verified only for a direct, accepted transform into that orthomosaic. |
| `thermoai/inference.py` | Persists the selected feature engine, fallback sequence and absolute-anchor verification flag in each image-registration manifest record. |
| `pyproject.toml` | Bumped package version to 2.1.10.10 and added an optional `localization` extra for PyTorch/PyCOLMAP. LightGlue is installed from its upstream Git repository by the dedicated installer. |
| `Install_Advanced_Localization_Components.bat` | Added an isolated optional installer targeting the existing version-specific private venv; logs installation, preserves existing PyTorch when present, and verifies optional imports. |
| `thermoai/api.py`, `thermoai/__init__.py`, `thermoai/dataset_builder.py`, `thermoai/ui.py`, `run_api.py`, `Launch_Solar_PV_Thermography_Detection_App.bat` | Synchronized runtime version markers to 2.1.10.10. |
| `README.md` | Documented the matcher chain, optional installation and absolute-geographic-anchor safeguard. |
| `tests/test_advanced_localization.py` | Added focused synthetic tests for learned matcher fallback, PyCOLMAP verifier fallback, feature quality gates and missing optional-dependency behavior. |
| `RELEASE_NOTES_v2.1.10.10.md`, `VALIDATION_v2.1.10.10.md` | Added release scope, implementation boundary and test results. |

## Matching and coordinate rules
- SIFT remains first; LightGlue/ALIKED is attempted only if SIFT cannot provide an accepted transform; PyCOLMAP verification is attempted last.
- All candidate engines feed the same homography acceptance checks: at least 14 inliers, 40% inlier ratio, median reprojection error at most 2.8 preview pixels, at least 1.2% raw-frame inlier hull coverage, and at least 12% feature spread on both axes.
- Camera pose data narrows the search window only. Relative two-view geometry is not a geographic anchor. Map output requires an independently accepted transform into the CRS-verified orthomosaic.
- Failure of any optional dependency is non-fatal and leaves the SIFT / safe image-pixel fallback intact.

## Regression hardening performed after the first integration run
| File | Change |
|---|---|
| `thermoai/config.py` | Clarified the canonical-taxonomy validation message while retaining strict 41-class/order enforcement. |
| `thermoai/dataset_builder.py` | Returned stable internal class keys from `classes_used` and `source_classes_used`; display names remain available in the detailed class records. |
| `thermoai/inference.py` | Added the explicit `used_fallback` response flag for orthomosaic decode/inference failure while retaining unconditional raw-image inference. |
| `thermoai/labelinspector.py` | Allowed the label editor to read legacy dataset YAML class names for inspection/editing only. Training and inference continue to enforce the canonical 41-class taxonomy. |
| `thermoai/ui.py` | Added the legacy application-name metadata alias without changing the displayed product name. |
| `Launch_SolarPV_Thermography_AI.bat` | Added a compatibility launcher filename using the current v2.1.10.10 launcher implementation. |
| `VALIDATION_v2.1.10.10.md` | Recorded full-suite results and the two remaining stale/invalid test fixtures explicitly. |
