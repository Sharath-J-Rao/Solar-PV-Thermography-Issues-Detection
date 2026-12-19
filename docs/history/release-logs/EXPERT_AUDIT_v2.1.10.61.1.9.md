# Multidiscipline source audit — v2.1.10.61.1.9

## Review status

AI-assisted review only; no external engineers or human sign-off are represented. Review lenses: PyTorch/GPU runtime, ML training operations, settings persistence, process lifecycle, Windows packaging and QA.

## Finding — high performance relevance: deterministic mode defaulted on

The app schema previously used `Deterministic=True` by default. The pinned Ultralytics 8.4.231 `BaseTrainer` passes this option to `init_seeds`; its utility activates PyTorch deterministic algorithms and cuDNN deterministic behavior. PyTorch explicitly documents that deterministic operations tend to have worse performance. This is a plausible contributor to low 4090 throughput even with AMP enabled.

**Resolution:** new settings default to false; existing persisted preferences remain unchanged. The runner warns when deterministic CUDA mode is still active and includes the effective value in run metadata. Resume runs inspect the checkpoint's args file because Ultralytics 8.4.231 restores checkpoint args and excludes `deterministic` from the permitted resume override set.

## Additional correctness finding — CUDA device metadata

Explicit `cuda:N` strings were not parsed when collecting GPU properties; the metadata could describe the process's current device instead of the configured device. Added explicit index parsing and regression tests.

## Validation limits

CPU-side regressions and static checks are recorded in `VALIDATION_v2.1.10.61.1.9.md`. The audit container has no CUDA GPU, no RTX 4090 and no labelled production dataset. It cannot certify speedup or precision/recall parity. Existing saved settings are not auto-migrated; operators must turn off Deterministic manually.
