# Implementation log — v2.1.10.61.1.8

## Finding — explicit CUDA device strings could disable automatic DataLoader workers

`resolve_device()` accepts torch-style values such as `cuda:0` and returns the string unchanged. The training worker selector previously recognized `cuda`, integer device IDs and `0,1`, but not `cuda:N`. With `AutoWorkers=True`, such a setting silently fell back to the manual worker count, which defaults to zero in a fresh configuration. That can make the GPU wait on synchronous data loading.

The same predicate used `isinstance(device, int)`, which also matches Python booleans. A boolean passed by an integration/client could therefore be treated as a GPU index.

## Resolution

- Explicit `cuda:N` strings are recognized case-insensitively.
- Boolean inputs are never treated as numeric device IDs.
- Objects exposing `.type == "cuda"` are accepted for forward-compatible callers.
- Existing worker-count heuristic, CPU-only behavior, user manual override and Windows cap remain unchanged.

## Regression coverage

`tests/test_training_worker_selection.py` now verifies `cuda:0`, `CUDA:1`, and boolean values. No existing regression tests were weakened or removed.
