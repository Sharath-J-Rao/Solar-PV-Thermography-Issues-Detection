# Release notes — v2.1.10.7

## Added
- Isolated training child process that uses the existing training handler.
- Atomic persistent training-run/job reservation and duplicate-run prevention.
- PID-aware recovery for live training workers after API restart.
- Safe cooperative training cancellation endpoint and UI control.
- Cancellation state/log/partial-metric persistence.

## Preserved
- 41-class taxonomy, indices 0–40; no four-class Builder Pack taxonomy imported.
- YOLO26-OBB N/S/M/L/X variants and existing optimizer/split controls.
- Folder-level selective supervision and current dataset builder.
- Reviewed Missed Issues feedback dataset integration from v2.1.10.6.
- Negative Samples crop/1024×1024 orthomosaic tiling.
- Three inference modes and raw-image-primary Option 2 with orthomosaic gap-fill.
- Severity remains excluded.

## Important limitations
- The training worker path and cancellation wiring passed focused smoke checks, but a real Ultralytics GPU training run was not performed in this environment.
- Inference jobs are not yet isolated in child processes.
- ONNX Runtime inference, LightGlue, PyCOLMAP, vendor-validated sensor adapters, clean-machine deployment acceptance and external production-platform connectivity remain outstanding.
