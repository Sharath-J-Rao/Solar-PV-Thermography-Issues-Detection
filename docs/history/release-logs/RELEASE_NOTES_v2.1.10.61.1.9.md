# Release notes — v2.1.10.61.1.9

## Training performance and resume diagnostics

- New settings files default `TRAINING.Deterministic` to `false`, avoiding a restrictive CUDA execution mode by default when single-run throughput is preferred.
- Existing saved settings are preserved; no user preference is silently migrated.
- Training metadata records the configured setting, checkpoint-effective setting, source of that value, and a performance note when deterministic CUDA execution is active.
- Training logs emit a clear warning when deterministic CUDA mode remains enabled.
- Resume diagnostics read the saved Ultralytics `args.yaml` without following symlinks. The metadata reflects checkpoint state, because pinned Ultralytics 8.4.231 does not allow `deterministic` to change through resume overrides.
- Explicit `cuda:N` device selection now reports the selected GPU index rather than always reporting the current CUDA device in run metadata.
- Added focused regression coverage for fresh defaults, saved-setting preservation, resume checkpoint settings, CUDA device recognition and GPU-index metadata selection.

## Validation boundary

This build was validated with CPU-side focused regression tests and static checks. No RTX 4090 was available; real epoch throughput, AMP behavior and precision/recall parity must still be measured on the target system.
