# Implementation log — v2.1.10.32

## 1. Training API synchronous preflight

- The public `/api/v1/train` route now validates a directly selected standalone dataset YAML before creating a training job or launching the child process.
- Missing YAML files and invalid / incomplete QC class taxonomies return HTTP 422 immediately.
- The child worker continues to repeat YAML and canonical-taxonomy validation before training. The early check is additive and does not weaken worker-side validation.
- Legacy temporary virtual-merge YAML requests are normalized before the preflight; requests using a dataset parent continue through the existing virtual-dataset preparation path.

## 2. CRS diagnostic consistency

- Updated the `polygon_area_m2` rejection message to explicitly identify both geographic and geocentric CRS inputs as unsupported for planar area calculations.
- The calculation itself is unchanged: projected linear coordinate systems remain supported, with axis unit conversion factors applied to return square metres.

## 3. Regression test updates

- Strengthened the invalid one-class YAML API test to verify no active job is left and the training lock is not reserved.
- Added a missing standalone YAML test to ensure a 422 response is returned before worker launch.
- Extended the CRS test to verify geocentric CRS rejection in addition to geographic CRS rejection and valid projected CRS area calculation.

## 4. Test execution

Command: `PYTHONPATH="$PWD" python -m pytest -q`

Result: **125 passed, 3 skipped, 58 warnings**.

The skipped tests are the three YOLO26-OBB adapter tests guarded by `pytest.importorskip("ultralytics")`; the optional `ultralytics` dependency is not installed in this environment.

## 5. Carried forward / still open

- All `.31` features and `.29` / `.30` regression fixes are retained.
- Full FastAPI-free inference worker extraction remains open.
- A persistent warm inference worker remains pending.
- TensorRT installation and safe CUDA environment setup remain incomplete; this increment does not claim to have validated or installed CUDA/TensorRT.
- Bounded parallel registration, further production exception review, multimodal RGB/reflectance support and calibrated photogrammetry remain future work.
- No user Testing Data was opened, changed or processed. No live inference, model training, GPU, Windows/OneDrive or real-site acceptance was performed.
