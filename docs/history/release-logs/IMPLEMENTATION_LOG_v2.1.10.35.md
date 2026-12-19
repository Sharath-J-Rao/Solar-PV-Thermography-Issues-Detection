# Implementation log — v2.1.10.35

## 1. Managed retention (`thermoai/retention.py`)

- Added startup maintenance for old `virtual_merge_*` folders under `cache/datasets` and superseded reviewed ZIP exports under a project's `exports` directory.
- The cleaner reads every project's jobs and exports before deleting anything. A database read error aborts before filesystem mutation.
- Active/retryable dataset references are retained. Current reviewed ZIPs and files belonging to an active reviewed-ZIP task are retained.
- Only real, non-linked managed roots and expected direct-child names are eligible. Original image-detection ZIPs are excluded.
- Added `SQLiteStore.delete_export_record` with an expected-path comparison to avoid deleting a record that changed during the sweep.
- Defaults are 14 days for virtual merges and 30 days for reviewed ZIPs; the API startup accepts `SOLARPV_VIRTUAL_MERGE_RETENTION_DAYS` and `SOLARPV_REVIEWED_ZIP_RETENTION_DAYS`.

## 2. Training staging disk preflight (`thermoai/training.py`)

- Estimates the exact bytes of registered negative samples copied into the temporary virtual dataset, plus conservative per-file and metadata overhead.
- Checks free space and safety reserve before creating the output folder.
- Default reserve is 256 MiB and can be changed with `SOLARPV_TRAINING_DISK_RESERVE_BYTES`.
- Persists the free-space/required/reserve values in the generated training manifest.
- Positive source dataset images remain in place and are not copied by this merge step.

## 3. Inference worker shutdown (`thermoai/inference_worker.py`)

- Added explicit shutdown cleanup for adapter/provider resources.
- Clears the adapter cache and runs garbage collection after EOF, `__stop__`, or a command-stream error.
- Attempts CUDA cache release only when PyTorch reports CUDA available; all cleanup errors are logged and do not hide job results.

## 4. Regression coverage

- Added tests for old cache removal vs active reference preservation.
- Added tests for stale reviewed ZIP deletion vs current reviewed ZIP preservation, including export-row cleanup.
- Added a fail-closed retention test.
- Added a low-disk dataset-preparation test proving the cache is not created on failure.
- Added worker cleanup tests for normal stop and command-stream failure.
