# Release notes — v2.1.10.8

## Added
- Direct ONNX Runtime OBB inference through the existing InferencePipeline. `.onnx` files use `ONNXRuntimeOBBAdapter`; `.pt` files continue through the existing PyTorch/Ultralytics adapter.
- The Detect & Review API accepts `.pt` and `.onnx` models, and the UI selector/help text now describes both. The separate ONNX export action correctly remains a `.pt` → `.onnx` operation.
- ONNX model validation checks OBB task, 41-class ordering, optional sidecar class-map/ONNX hashes, tensor type and dimensions, input resolution and exported max detections. Export sidecars explicitly record `task=obb` and `class_count=41`.
- ONNX input preprocessing performs RGB letterboxing and NCHW FP32 normalization. Per-image resize/padding transforms are retained and every decoded OBB corner is mapped back into the original source-image/tile pixel coordinates before entering the shared inference pipeline. X and Y resize ratios use the actual rounded resize dimensions independently.
- Reuses the existing `ONNXDetector` session/provider wrapper and `decode_yolo26_obb_onnx_output`; no second inference pipeline or OBB decoder was created. Both raw one-to-many output and NMS-free one-to-one seven-value OBB rows use the canonical decoder.
- CUDAExecutionProvider is preferred when installed and requested; CPUExecutionProvider is the fallback. The standard `inference` extra installs CPU `onnxruntime`; a compatible GPU runtime must be installed separately to use CUDA.

## Preserved
- 41-class taxonomy (indices 0–40), all training controls and folder-level supervision.
- Isolated training child worker and safe cancellation from v2.1.10.7.
- Reviewed Missed Issues feedback integration from v2.1.10.6, using the existing Draw Box tool, canonical annotation exporter and dataset builder.
- Negative Samples clipping and 1024×1024 orthomosaic tiling.
- Three inference modes; Option 2 remains raw-image-primary with orthomosaic detections used only as gap-fill.
- Severity remains excluded.

## Limitations / acceptance still required
- ONNX Runtime is not installed in this build environment. The adapter and complete API path were exercised using a deterministic mocked ONNX Runtime session; a real exported ONNX file/session has not been run here.
- `.pt` versus `.onnx` numerical, OBB geometry and site-level parity must be measured using a real trained checkpoint and representative thermal imagery before production acceptance.
- CUDA provider selection was not tested on a compatible Windows GPU/CUDA/cuDNN environment.
- Inference jobs still execute in background threads; inference worker-process isolation, restart recovery and safe cancellation remain.
- LightGlue feature matching and PyCOLMAP multi-image triangulation remain. OpenCV registration is still the existing fast path.
- Vendor-validated DJI/FLIR/Sentera radiometric adapters, clean-machine Windows deployment, path/API security review and field validation remain.
- External production-platform connectivity is deferred until the target platform/API/authentication contract is available.
