# Release notes — v2.1.10.28

## Included

- Inference worker startup and child-process lifecycle hardening.
- Explicit ONNX Auto/CPU/CUDA/DirectML selection and persisted provider/fallback reporting.
- Windows deployment preflight and managed-folder reparse-point checks.
- Removal of the duplicate byte-identical AI-named launcher; canonical application launcher retained.
- Backup/restore and support-bundle filesystem hardening.
- Updated README, status, implementation register, implementation log, audit and validation report.

## Deferred / excluded

- PIX4Dmapper, PIX4Dmatic and Metashape calibration/photogrammetry support: later increment.
- Independent test-set evaluation (#10), Auto/MuSGD qualification (#13), radiometric adapters (#16), real-site qualification (#19) and GitHub publication (#21): excluded/not required.
- AI Assistant, AI-controlled training/inference and MCP: last stage.

No tests were run or modified; Testing Data was not accessed. Windows and GPU acceptance remain pending.
