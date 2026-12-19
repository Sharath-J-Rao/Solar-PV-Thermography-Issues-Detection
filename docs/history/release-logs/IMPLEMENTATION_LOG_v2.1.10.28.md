# Implementation log — v2.1.10.28

## Base

Recovered from the user's Library copy of `SolarPV_v2.1.10.27.zip`. This release carries forward the `.27` application source and applies the changes below.

## Implemented source changes

### 1. Inference worker and job lifecycle (#12)

- Added the missing `pathlib.Path` import used by the inference worker's cancellation path.
- If the parent process cannot persist the inference or training worker PID/identity, it now terminates the child instead of leaving an untracked worker running and records the launch failure.
- The inference supervisor now records unexpected worker exits as failed jobs, recognizes a clean exit during cancellation, logs supervision errors, and removes process bookkeeping in a `finally` path. Training worker launch now validates its cache/log paths, writes its private context exclusively, and reaps a child if attachment fails.
- Worker startup/shutdown states remain persisted in the job record; existing result data is not intentionally discarded.

### 2. ONNX provider handling (#14)

- Provider selection now distinguishes `auto`, CPU, CUDA and DirectML requests.
- Auto preference is CUDA, then DirectML, then CPU.
- An explicit CUDA or DirectML request falls back to CPU only; it does not silently substitute a different accelerator.
- Provider selection reports the requested provider, actual selected provider, providers available in the runtime, providers active in the created session and any fallback reason.
- ONNX inference progress persists that provider report for the job. The provider status endpoint and Settings help text explain the selection and fallback behavior.
- This is provider selection/reporting integration, not proof of hardware parity. No CUDA/DirectML execution was performed for this release.

### 3. Windows deployment and duplicate launcher cleanup (#17)

- Removed `Launch_SolarPV_Thermography_AI.bat` after confirming it was byte-identical to `Launch_Solar_PV_Thermography_Detection_App.bat`.
- Kept `Launch_Solar_PV_Thermography_Detection_App.bat` as the single canonical application launcher.
- Added `Check_Real_Directory.ps1` to reject existing symbolic-link, junction and other reparse-point folders; first-run non-existent install paths are allowed before creation and checked again after creation.
- The launcher checks the application install folder and each managed `data`, `runs`, `models`, `logs` and `cache` directory before using it.
- Deployment preflight now requires the canonical launcher and required worker/security files, checks version markers and rejects linked/reparse-point managed paths. Its default application-root location points to the package root.

### 4. Filesystem, backup/restore and support-bundle hardening (#18)

- Shared path detection treats Windows reparse points as unsafe alongside symbolic links and fails closed when path inspection fails.
- Managed database/configuration/backup paths reject linked and non-regular files.
- Configuration and rollback copies use a verified regular-file handle and exclusive destination creation.
- Restore checks archive source identity, validates archive-member size and SHA-256 while extracting, and refuses linked managed targets before applying data.
- Support-bundle collection skips linked/reparse-point log folders and files, verifies the opened log file identity, and keeps its output under the application directory.
- Inference cancellation signal and worker log paths reject linked/reparse-point paths.

## Scope deliberately not implemented in this increment

- PIX4Dmapper, PIX4Dmatic and Metashape camera calibration and photogrammetry bundle parsing (#15) are deferred to a later increment.
- #10 independent test-set evaluation, #13 Auto/MuSGD qualification, #16 vendor radiometric adapters, #19 real-site qualification and #21 GitHub publication are not included, per the user's directions.
- AI Assistant, AI-controlled training/inference and MCP work remain last.
- Testing Data was not accessed. Test files were not modified and no tests were executed.

## Runtime acceptance still required

- Clean Windows installation and reparse-point behavior on supported Windows versions.
- Actual CUDA and DirectML provider initialization on representative hardware, with approved model/tensor parity evaluation.
- Full production security acceptance and any hosted security scanner runs.
