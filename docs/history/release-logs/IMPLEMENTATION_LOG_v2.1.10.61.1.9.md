# Implementation log — v2.1.10.61.1.9

## Finding: deterministic CUDA training was enabled by default

The training settings schema used `Deterministic=True`. In pinned Ultralytics 8.4.231, the trainer calls its seed initializer with the `deterministic` argument; that utility configures deterministic PyTorch algorithms and cuDNN deterministic behavior. PyTorch documents that deterministic operations tend to have worse performance. AMP does not remove this constraint.

### Changes

- Changed only the default for new settings files to `Deterministic=False` and expanded the field hint.
- Preserved all existing saved values, including `true`; users must opt out explicitly in the Training Parameters UI if an older installation saved the prior default.
- Added a warning to the training log and `run_metadata.json` whenever deterministic CUDA mode remains active.
- For resume runs, read checkpoint `args.yaml` without following links and report the checkpoint-effective mode. Pinned Ultralytics 8.4.231 excludes `deterministic` from its resume override allowlist, so a new run from weights is needed to change it.
- Corrected GPU metadata to use an explicit `cuda:N` index when configured.
- Added focused regression tests; no existing tests were changed.

### Not claimed

No 4090 benchmark was possible here. The code removes a known performance constraint; the measured improvement and model quality impact remain target-host acceptance items.
