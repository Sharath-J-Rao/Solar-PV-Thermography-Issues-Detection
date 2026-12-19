# Engineering audit — v2.1.10.26

## Requested partial items

| Register item | v2.1.10.26 source status | Remaining qualification |
|---:|---|---|
| 12 — inference recovery and Windows lifecycle | **Implemented in source** | Windows process start-identity/restart acceptance must execute on a real Windows install. |
| 14 — ONNX CPU/CUDA/DirectML integration and parity | **Implemented in source** | Real CPU/CUDA/DirectML model parity needs ONNX Runtime and the corresponding target hardware; this build environment has no ONNX Runtime or accelerator. |
| 15 — localization and camera calibration validation | **Implemented in source** | Representative DJI Terra/PIX4D/ODM/Metashape exports and real raw-image/orthomosaic site tests are still required. |
| 17 — Windows clean-machine deployment | **Preflight and CI implementation complete** | A clean-machine Windows workflow must execute; it cannot be simulated by the Linux build container. |
| 18 — production security acceptance | **Regression tests and scanning workflows implemented** | CodeQL, Bandit and pip-audit results remain pending actual workflow execution. |

## Key implementation details

- Job recovery relies on operating-system process-creation identity, not PID reachability alone. Old PID-only records are treated as interrupted.
- ONNX `Provider` is now actually consumed by the inference adapter. Explicit accelerator selection falls back to CPU only with a recorded reason. A single available provider cannot be reported as a parity pass.
- Camera position data cannot independently create a georeferenced detection. It only narrows the search region; accepted transforms still require image-feature geometric evidence.
- Deployment preflight verifies the installation before the local API starts and records a JSON report beneath the selected application folder's `logs` directory.
- Security regression checks supplement, but do not replace, the configured static-analysis and dependency-audit jobs.

## Not included in this batch

- Register item 21 (GitHub source publication): excluded per user instruction.
- AI Assistant, AI-controlled model operations and MCP gateway: remain last.
- External production platform connector: remains deferred.

## Honest acceptance boundary

Source implementation and local regression tests are complete for this batch. Hardware, vendor-file, clean-Windows and hosted-security-scan acceptance is still pending because those execution environments/services were not available here. Those are not marked as passed.
