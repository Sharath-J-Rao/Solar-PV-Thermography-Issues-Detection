# Implementation log — v2.1.10.8

## Protected baseline
- Built from v2.1.10.7. Preserves the training-worker isolation/cancellation stage and reviewed-missed-issue feedback integration.
- 41-class taxonomy remains authoritative (model indices 0–40); no four-class taxonomy imported.
- Existing `.pt` PyTorch/Ultralytics inference remains intact.
- Severity remains excluded.

## Workstream C — real ONNX Runtime inference path
- Connected ONNX Runtime to the existing Detect & Review flow. `.onnx` model files now use `ONNXRuntimeOBBAdapter`; `.pt` files continue through `YOLO26OBBAdapter`. Both implement the same `predict`/`predict_batch` interface and are consumed by the existing `InferencePipeline`.
- Reused `ONNXDetector` for session/provider selection and `decode_yolo26_obb_onnx_output` for the canonical OBB decoder; no duplicate output decoder or second inference pipeline was added.
- Added fixed-size RGB letterbox preprocessing to the ONNX input tensor contract, then converts to NCHW float32 `[0,1]`.
- Adapter validates embedded task metadata (`obb`), 41 ordered class names, optional app sidecar class-map hash and ONNX SHA-256, tensor shape/type, input resolution and exported `max_det`.
- Supports both YOLO26 end-to-end OBB rows `(batch, detections, 7)` and raw OBB output with `4 + 41 + 1` channels via the existing decoder. End-to-end output is not passed through a second NMS stage.
- Uses CUDAExecutionProvider when requested and installed; CPUExecutionProvider is required and used as fallback. The standard runtime installation extra installs CPU ONNX Runtime.
- Updated Detect & Review model selection to accept `.pt` checkpoints or validated `.onnx` exports.

## Verification performed
- Python compilation: passed.
- Embedded UI JavaScript: `node --check` passed.
- Synthetic ONNX Runtime session: passed (mocked session, not a real ONNX file). It validated OBB task metadata, all 41 class names/order, provider fallback, batch interface and class index 40 OBB decoding.
- Training worker and safe-cancellation checks from v2.1.10.7 remain in the baseline.
- Test files unchanged; automated tests were not run.
- Real ONNX Runtime session with an exported model, GPU provider test and `.pt` vs `.onnx` site-level parity evaluation were not available and remain acceptance requirements.

## Still outstanding
- Inference jobs still use in-process/background-thread execution; persistent worker process isolation, restart handling and cancellation for inference remain.
- Actual `.pt` / `.onnx` numerical and geographic output parity on representative thermal/site images remains unverified.
- LightGlue feature matching and PyCOLMAP multi-image triangulation remain.
- Vendor-validated DJI/FLIR/Sentera radiometric adapters require representative source files, vendor reference outputs and licence review.
- Windows clean-machine deployment, local API security/path-boundary review and field validation remain.
- External production-platform adapter remains deferred until target API/authentication details are supplied.

## Final integration corrections
- Enabled `.onnx` at the API request-validation boundary; previously the worker adapter existed but the route rejected ONNX before inference could start.
- Added inverse letterbox coordinate restoration with separate actual rounded X/Y scales and per-image pad offsets so OBB polygons returned to original image/tile pixels.
- Added `task=obb` and `class_count=41` explicitly to application-generated sidecars.
- Removed stale UI/README messaging that said ONNX inference was not enabled.
- End-to-end API smoke check used a deterministic mocked ONNX Runtime session and verified one persisted class-index-40 detection.
