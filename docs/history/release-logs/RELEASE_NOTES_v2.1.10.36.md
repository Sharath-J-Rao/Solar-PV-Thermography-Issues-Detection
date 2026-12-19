# SolarPV v2.1.10.36 release notes

## Added

- Make Dataset raster-tile disk-space estimation and configurable reserve before tile PNG generation.
- Persisted disk preflight summary in dataset export manifest and build response.
- Persistent worker command-channel recovery after a broken pipe or exited process.
- Stale process stdin-handle cleanup and process-identity-safe supervisor cleanup.

## Fixed

- Broken worker command pipes are no longer left cached for subsequent dispatch attempts.
- API worker-attach failure no longer duplicates process termination logic after controller cleanup.
- Make Dataset low-space rejection leaves no staging dataset or partially published output.

## Validation

Focused suite: 43 passed, 4 warnings. The next full pytest checkpoint is `.40`. TensorRT remains optional. Windows/GPU/real-site acceptance remains outstanding.
