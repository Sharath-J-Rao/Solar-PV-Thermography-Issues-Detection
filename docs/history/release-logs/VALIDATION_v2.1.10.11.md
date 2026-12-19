# Validation report — v2.1.10.11

## Local checks
| Check | Result |
|---|---|
| Full suite: `python -m pytest -q` | **100 passed, 3 skipped, 0 failed** (8.40 s). |
| `python -m compileall -q thermoai run_api.py run_training_worker.py` | Passed. |
| ZIP integrity | Checked after packaging; see final package checksum in the handoff. |
| Secret-pattern scan over source/docs/config | No matching credential/private-key patterns found. |
| `python -m pip check` | Reports one unrelated shared-environment conflict: MoviePy 2.2.1 requires Pillow `<12`, installed Pillow is 12.3.0. MoviePy is not declared by this project. |

## Skips and warnings
- Three tests in `tests/test_yolo26_obb.py` skip because `ultralytics` is not installed in this build environment. They cover the pinned YOLO26 YAML/forward/backward and ONNX export/runtime contract.
- Two `Rasterio NotGeoreferencedWarning` warnings originate from a deliberately ungeoreferenced synthetic test fixture; they do not represent a production raster read.

## CI and deployment boundary
- GitHub Actions workflow added for Linux/Python 3.10 and 3.12, Windows/Python 3.10, and a separate training-runtime job installing the pinned YOLO26-OBB extra. Remote workflow results are pending the push.
- The local build environment is Linux/Python 3.13. Windows GUI, CUDA, native optional localization dependencies and full vendor SDK integration were not exercised.

## Accuracy and performance boundary
The release improves validation correctness and removes avoidable image-preview failures; it does not establish detector accuracy gains. Accuracy must be evaluated on representative sites with independently reviewed labels. Performance work remains benchmark-driven: no tile-size, overlap, batch-size or confidence defaults were altered without a representative workload baseline.
