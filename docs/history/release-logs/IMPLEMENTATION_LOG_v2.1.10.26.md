# Implementation log — v2.1.10.26

## Scope

Completed the code-level work for the five remaining partial register entries requested in this batch: 12, 14, 15, 17 and 18. Register item 21 (GitHub publication) was explicitly excluded at the user's direction. AI items 5–7 and external connector item 20 remain deferred.

## 12. Inference job recovery and Windows lifecycle

- Training and inference workers are launched in isolated process groups/sessions (`CREATE_NEW_PROCESS_GROUP` on Windows; a new session on POSIX) with stdin disconnected and file descriptors closed.
- Recovery now preserves a live worker only when its current operating-system process-creation identity equals the exact identity persisted at worker attachment.
- Legacy PID-only jobs are conservatively marked `interrupted`; a recycled PID is never sufficient evidence to keep a job running.
- Inference worker cancellation markers are removed in a `finally` block after the worker has written its terminal job state.
- Existing worker supervision continues to convert an unreported process exit into a durable failed job with a log reference.

## 14. ONNX CPU/CUDA/DirectML provider integration and parity

- Global Settings `DETECTION.Provider` is now wired to the actual `.onnx` adapter and included in the model-adapter cache key.
- Supported selections: CPU, CUDA, DirectML (`DmlExecutionProvider`) and `auto`.
- Accelerator selection reports the requested provider, active session providers and fallback reason. Failed/unavailable accelerators fall back to CPU; CPU initialization failure remains a hard error.
- DirectML session options use sequential execution and disable the ORT memory pattern as required by that execution provider.
- Added `/api/v1/system/onnx-providers` and an in-settings provider availability panel.
- Added optional `directml` Python extra and `Install_ONNX_DirectML_Components.bat`. It replaces the mutually exclusive ONNX Runtime distribution in the app's private environment and verifies the DirectML provider is exposed.
- Added `ONNXDetector.validate_provider_parity()` and `onnx_provider_parity.py` to compare raw output tensors on identical deterministic input. The tool reports unavailable/failed providers and cannot pass unless two providers were actually compared.

## 15. Localization and camera calibration validation

- Calibration root CRS and optional override CRS are parsed before scanning.
- Calibration folder traversal does not follow symbolic-link directories and excludes symbolic-link files.
- Non-regular and unusually large calibration entries are skipped with diagnostics.
- Geographic camera coordinates must be finite and within longitude/latitude bounds; altitude must be finite when supplied.
- CRS transformation uses `errcheck=True`; invalid/out-of-domain coordinates are recorded as warnings rather than silently used.
- Embedded EXIF GPS positions receive the same finite/range checks.
- The registrar tracks successful external pose lookups. Camera coordinates remain search hints only; SIFT/LightGlue/PyCOLMAP correspondence verification and the existing geometric-quality gate remain mandatory before an image-to-orthomosaic transform is accepted.

## 17. Windows clean-machine deployment

- Added `thermoai.deployment.run_preflight()` and `deployment_preflight.py`.
- Preflight checks Python >=3.10, required application files, active version-marker consistency, `pip check`, required imports, persistent folder write access, SQLite create/read/integrity, canonical 41-class taxonomy and ONNX Runtime provider availability.
- Both Windows application launchers run preflight before application startup. Runtime dependency marker advanced to revision 3 so old installations re-check/reinstall the current dependency profile.
- Windows CI now includes the deployment preflight step. A Windows runner result is not available in this local build session; the clean-machine Windows acceptance therefore remains an external execution requirement.

## 18. Production security acceptance

- Added security regression tests for backup refusal of linked managed settings, restore refusal of linked managed targets, support bundle exclusion of linked logs, support bundle refusal of a linked cache path, and unsafe ZIP member paths.
- ZIP validation now checks member path safety before the allowed-member inventory check, producing an explicit unsafe-path rejection.
- Security workflow now includes the regression tests plus CodeQL (Python/Actions), high-severity/high-confidence Bandit, pip-audit profiles, and a Windows DirectML dependency audit.
- These checks are configured but CodeQL/Bandit/pip-audit workflow execution cannot be claimed until the workflow actually runs in GitHub. Local regression tests are recorded in the validation report.

## Release integration

- Application version updated to `2.1.10.26` in Python package metadata, application package, UI title, generated dataset metadata and Windows launchers/installers.
- Added provider parity diagnostic and deployment preflight scripts to the source package.
- Preserved the 41-class taxonomy, review edits, exclusion/undo, reviewed JPEG export, TIFF metadata inventory, test-data folder setting and module dimensions (2.3 m × 1.1 m default).
- No GitHub publication was attempted (item 21 excluded). No AI Assistant/provider chat, AI operations or MCP gateway was implemented.
