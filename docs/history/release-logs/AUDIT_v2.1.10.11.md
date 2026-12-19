# Engineering audit — v2.1.10.11

## Audit scope
Reviewed the supplied v2.1.10.10 source tree and the v2.1.10.11 changed paths, focusing on architecture boundaries, training supervision, annotation preview ingestion, loopback API exposure, packaging/CI and regression coverage. This is a source-level audit plus local automated tests, not a full independent formal security review or site acceptance.

## Findings resolved in v2.1.10.11
| Finding | Resolution | Regression evidence |
|---|---|---|
| Training could proceed based only on the presence of a manifest path, without validating its full data contract. | Added schema, canonical 41-class, group mapping, class-index uniqueness/range and group class-name consistency checks before model construction. | `tests/test_supervision_manifest.py`; `test_invalid_supervision_fails_before_model_build`. |
| Annotation overview code was raster-centric and failed for ordinary JPEG/PNG image assets. | Added bounded image decoding/resizing for regular image assets and retained GeoTIFF raster-window behavior. | `tests/test_annotation_image_overview.py::test_annotation_overview_supports_jpeg_source_images`. |
| Local-only API had no explicit Host-header rebinding or cross-origin write guard. | Added loopback Host allowlisting, same-host/same-port Origin checks for state-changing browser methods and defensive response headers. | Host, Origin and response-header tests in `test_annotation_image_overview.py`. |
| Two existing test failures were not testing the current production contract. | Updated the launcher test for the current path resolver and supplied a valid dataset/supervision fixture to the training test; strengthened assertions against reserved-argument override. | Full local test suite. |
| CI coverage was insufficient to exercise Windows and the pinned training stack. | Added a Linux/Windows Python matrix plus separate pinned YOLO26-OBB job. | Workflow definition added; remote Actions results pending the GitHub push. |

## Architecture review
- The application remains a local FastAPI/browser desktop application with separated ingestion, annotation, geometry, inference, storage, training and UI modules.
- Training uses a child process; inference jobs use a child process with a supervisor thread in the API process. The SQLite job store remains the durable status source.
- The GPU inference run lock and ONNX export lock continue to serialize competing GPU-heavy work.
- Heavy Torch/Ultralytics imports are kept out of the API preflight validation module.
- Existing product invariants remain: 41 classes; raw-image-primary Option 2; orthomosaic vectors as gap-fill only; folder-level masks only during train/validation; no per-image manual class selection at inference.
- No migration to a multi-service architecture was made; the existing monolithic application packaging is preserved.

## Remaining findings / production gates
| Priority | Work remaining | Why it remains open |
|---|---|---|
| P0 | Windows clean-machine installation and GUI acceptance | This build environment is Linux; batch/PowerShell launchers and native file dialogs require real Windows validation. |
| P0 | Pinned YOLO26-OBB forward/backward, real training and CUDA inference | `ultralytics==8.4.231` is not installed here; the three runtime-dependent tests skip. The GitHub Actions pinned-runtime job must complete and a target GPU smoke run remains required. |
| P0 | Site detection and geospatial accuracy acceptance | Requires representative thermal images, reference issue labels, orthomosaic/flight metadata and independent ground-control coordinates. No synthetic-only accuracy claims. |
| P0 | DJI/FLIR/Sentera radiometric adapter verification | Requires sample files, vendor decoder/reference temperatures and licence review. Do not infer Celsius values from palette/RGB data. |
| P1 | Backup/restore and retention workflow | Persistence exists, but a complete user-facing backup, restore, compatibility and disaster-recovery cycle is not yet accepted. |
| P1 | Ingestion malformed-input, limits and boundary hardening | Broader fuzzing/fixture coverage across very large, truncated, multi-page and malformed thermal formats is still needed. |
| P1 | Production diagnostics and operational recovery | Add structured log rotation/correlation, actionable startup diagnostics, worker cleanup, process lifecycle recovery and support bundles. |
| P1 | ONNX export/runtime parity on supported target providers | CPU/GPU runtime parity and representative checkpoint exports need target-environment verification. |
| P1 | Optional LightGlue/ALIKED/PyCOLMAP runtime | Synthetic fallback tests exist; native Windows/CUDA package installation and real-flight matching remain unverified. |
| P2 | Performance benchmark and memory/throughput baselines | Profile representative large orthomosaics, large raw-image batches and multi-run cancellation/restart scenarios before tuning defaults. |
| P2 | Dependency and security scanning | CI currently validates dependency consistency and tests, but no automated SAST/SCA scanner is configured in this increment. |

## Explicit non-claims
- No claim that the application is defect-free or runtime-error-free in every target environment.
- No claim of survey-grade geolocation, model accuracy, radiometric accuracy or production GPU readiness.
- No assertion that every item in the implementation register is complete. The remaining items above remain tracked.
