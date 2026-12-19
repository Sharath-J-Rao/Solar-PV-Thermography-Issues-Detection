# Release notes — v2.1.10.32

## Included

- Synchronously validate directly selected standalone training dataset YAML files before creating a job or starting a worker.
- Return HTTP 422 for missing standalone YAML files and invalid / incomplete QC class taxonomies; retain worker-side validation as defense in depth.
- Improve geographic/geocentric CRS diagnostics for planar area calculations.
- Add regression coverage for preflight rejection, lock/job state preservation and geocentric CRS rejection.
- Retain all `.31` NoData and ONNX contract work plus prior `.29` / `.30` production fixes.

## Automated test result

**125 passed, 3 skipped, 58 warnings.** The three skipped tests require the optional `ultralytics` dependency, which is not installed in this test environment. See `VALIDATION_v2.1.10.32.md`.

## Deferred / not claimed

- Full FastAPI-free inference worker runtime and warm persistent worker.
- Complete CUDA/TensorRT installation workflow and provider parity.
- Bounded parallel raw-frame registration.
- Multimodal RGB/reflectance/DSM model support.
- PIX4Dmapper, PIX4Dmatic and Metashape calibrated photogrammetry projection.
- Windows/OneDrive clean-machine, GPU and production-site acceptance.

Testing Data was not accessed or modified.
