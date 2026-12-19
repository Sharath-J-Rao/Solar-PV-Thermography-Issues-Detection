# Validation — v2.1.10.43

| Validation | Result |
|---|---:|
| Focused service/worker/identity/pose/inference/API tests | 74 passed |
| Focused test warnings | 26 |
| Python compileall | Passed |
| Full pytest suite | Not run (next checkpoint `.45`) |
| Native Windows process acceptance | Not run |
| NVIDIA CUDA provider parity | Not run |
| Real-site geospatial/accuracy qualification | Not run |

The test run includes `test_inference_service_boundary.py`, `test_worker_control.py`, `test_job_recovery_identity.py`, `test_inference_worker_runtime.py`, `test_pose_weighted_geonms.py`, `test_advanced_localization.py`, `test_obb_tiling_geo.py`, `test_inference.py` and `test_api_workflows.py`. The two direct pose-parser tests also passed (CSV and XMP explicit off-nadir values).

The API warnings are FastAPI `on_event` deprecations. No full production acceptance is claimed.
