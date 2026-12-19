# SolarPV LLM handoff — v2.1.10.45

Start from this release. Read `STATUS.md`, `AUDIT_v2.1.10.45.md`, `IMPLEMENTATION_LOG_v2.1.10.45.md`, `RELEASE_NOTES_v2.1.10.45.md`, and prior audit/handoff documents as needed.

User constraints: do not run or modify tests unless explicitly authorized; TensorRT remains optional; no severity scoring; keep Poly and Thin-film datasets in separate folders/masks; thin-film hotspot-like inference remap to PID class ID 7 is on hold and inference-only if later authorized.

Current next priorities:
1. Continue extracting the full inference execution pipeline from API-owned closures into framework-independent services.
2. Build a safe bounded inference raster prefetch pool with per-thread reader ownership and cancellation propagation.
3. Continue API/UI/store modularization in small slices; avoid broad behavior changes.
4. Complete Windows worker lifecycle acceptance and NVIDIA CUDA/ONNX parity only on the target hardware.
5. Plan multi-band RGB/reflectance/DSM model architecture as a separate model/data compatibility project; do not silently change the 3-channel detector.
6. Keep PIX4D/Metashape projection, MCP Co-Pilot and AI-controlled training as separate planned major items.
7. Keep TensorRT optional.

Do not claim production certification from source presence alone. No test suite was run or modified for .45.
