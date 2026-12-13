# Current status — Solar PV Thermography Detection App 2.1.10.69.4

## Current baseline

- The package baseline is version **2.1.10.69.4**.
- The uploaded source snapshot is commit `b9cf0c95d846eb4147b23acd98308cfeeddff3d2`.
- The application retains the current 41-class thermal inference contract, YOLO26-OBB workflow, orthomosaic tiling, raw-image-primary Option 2 workflow, training workflow and Detect & Review persistence.
- ONNX Runtime provider selection supports automatic CUDA/DirectML/CPU selection; runtime availability does not itself prove accelerator performance or numerical parity.
- TensorRT is not a standard or optional dependency in the current installer profiles.

## Validation boundaries

Do not interpret historical validation notes as a fresh acceptance run. Real-site precision/recall, Windows clean-machine installation, target GPU throughput, camera-specific metadata handling, hosted concurrent-user load and external MCP interoperability require their respective environments and representative inputs.

The current production audit follow-up is being applied directly to `main`. The active implementation log and validation record are in `docs/IMPLEMENTATION_LOG_v2.1.10.69.4.md` and `docs/VALIDATION_v2.1.10.69.4.md`.

## Historical records

Versioned audit, implementation, gap, progress, roadmap, release-note and validation files are retained under `docs/history/release-logs/`. Archived PDFs are in `docs/history/reference/`. These are retained for provenance, not treated as active instructions.
