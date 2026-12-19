# Validation record — v2.1.10.8

| Check | Result | Notes |
|---|---|---|
| Python compilation | PASS | Full application package compiled. |
| Embedded UI JavaScript | PASS | Extracted from `thermoai/ui.py` and checked using `node --check`. |
| ONNX adapter contract | PASS (mocked runtime) | OBB task metadata, all 41 class names/order, CPU fallback, fixed batch and class index 40. |
| Letterbox inverse geometry | PASS (synthetic) | Non-square image coordinates restored from model-input coordinates using actual rounded X/Y scales and padding. |
| ONNX API end-to-end | PASS (mocked runtime) | `POST /api/v1/detect` with `.onnx` in standalone-image mode completed through the existing InferencePipeline, persisted a class-index-40 detection and returned it from the job endpoint. |
| ONNX Runtime installation | NOT AVAILABLE | `onnxruntime` is not installed in this environment; end-to-end path used a deterministic mocked session. |
| `.pt` / `.onnx` field parity | NOT RUN | Requires real exported checkpoint and representative site thermal imagery. |
| CUDAExecutionProvider | NOT RUN | Requires compatible ONNX Runtime GPU/CUDA/cuDNN environment. |
| Existing training worker handoff/cancellation | PASS in v2.1.10.7 | Reused unchanged. |
| Protected training/Negative Samples/registration engines | UNCHANGED | Core engines compared against v2.1.10.7 baseline. |
| Existing tests directory | UNCHANGED | Test files were not modified and the suite was not run, per instruction. |
| ZIP archive | Pending final packaging | Integrity check recorded with release delivery. |
