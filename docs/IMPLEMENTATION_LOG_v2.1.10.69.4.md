# On-screen implementation log — v2.1.10.69.4

This log is maintained in the repository and the key entries are also reported in the live conversation.

## 2026-12-13 — Detection runtime and Windows regression pass

### 1. Detection `project_id` UnboundLocalError
- **Observed:** `local variable 'project_id' referenced before assignment` during Detect & Review.
- **Root cause:** `InferenceJobRunner.run_detection_job` assigned `project_id` and `run_id` only inside the optional raw-image image-ZIP block, but the completion/evidence-compaction path uses `project_id` unconditionally. Orthomosaic-only jobs do not enter the ZIP block.
- **Fix:** added `_persisted_inference_job_identity`; load and validate project/run identity from the persisted inference job immediately after it is retrieved, before optional image-ZIP logic. The ZIP path now reuses the validated variables.
- **Regression coverage:** added valid orthomosaic/no-raw-image identity coverage and missing project/run/wrong-kind cases.
- **Commit:** `3e600bf57cbccb8ac57fbab7f414ba2b679a5ed2`.

### 2. Windows MCP integration-command assertion
- **Observed:** Windows test expected the pip cache path to be embedded in a `cmd.exe` command that actually invokes the dedicated MCP installer.
- **Root cause:** test encoded the non-Windows direct-pip command contract for the Windows installer path.
- **Fix:** assert the Windows command invokes `Install_MCP_Components.bat`; separately verify that the installer configures `%INSTALL_DIR%\\cache\\pip` and passes it to pip. Non-Windows still asserts `--cache-dir` in the direct command.

### 3. Windows raster-display cache invalidation
- **Observed:** test changed a small GeoTIFF in place, restored mtime and expected ctime/inode change. Windows does not guarantee that ctime behaves like POSIX change-time.
- **Fix:** include a BLAKE2b content fingerprint for small raster assets (up to 8 MiB) in the display-profile cache key. Large orthomosaics remain stat-keyed to avoid full-file hashing during map tile requests.
- **Regression coverage:** existing same-size/same-mtime content-change test now validates the new fingerprint path.

### 4. CUDA DataLoader worker test
- **Observed:** Windows expected 6 workers while the code intentionally caps CUDA auto-workers at 4 on Windows.
- **Fix:** split expectations by explicit platform; Linux check expects 6 from 12 CPUs, Windows check expects the documented 4-worker cap.

### Validation state
- Latest run before these changes: Linux Python 3.10/3.12, pinned YOLO26-OBB runtime and Ruff/mypy passed; Windows suite failed with the above 3 assertions. Security dependency audits found vulnerable locked/transitive versions and remain open. New CI is required to validate the current commits.
