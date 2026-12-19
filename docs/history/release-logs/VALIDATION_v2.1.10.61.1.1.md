# Validation — v2.1.10.61.1.1 audit progress snapshot

## Current focused verification

- `python -m compileall -q thermoai`: passed.
- Current focused regression selection covering deployment preflight, hosted chunk resource safety, hosted mode, backup/restore, training worker isolation/selection/control, accelerator reservation and FastAPI request injection: **37 passed**.
- Version marker consistency check: all required active package and launcher files use `2.1.10.61.1.1`.
- ZIP CRC/integrity check: performed after packaging.

The run emitted FastAPI `on_event` deprecation warnings from the existing startup/shutdown registration. These are warnings, not test failures.

## Previously recorded validations retained as history

- v2.1.10.73 focused non-overlapping selections: **163 passed** (see `VALIDATION_v2.1.10.73.md`).
- v2.1.10.71 audit selection: **106 passed, 2 skipped**; the skipped optional MCP tests require the MCP SDK (see `VALIDATION_v2.1.10.71.md`).
- Prior audit syntax/compile sweep: 139 Python source files parsed/compiled.

These are separate historical runs, not a single aggregate test command.

## Not accepted in this environment

- RTX 4090 steady-state throughput, AMP parity, VRAM utilization and real validation precision/recall.
- Windows installer/update/uninstall, CUDA provider parity, process spawn/tree management and restart recovery on the customer's target PC.
- Real-site thermal precision/recall and unseen-site generalization.
- External MCP SDK/host interoperability.
- 100 GiB production upload soak testing and customer-filesystem COG sizing.
- Multi-node/object-store locking and disaster recovery.

No production GPU, target Windows host, labelled production site, 100 GiB orthomosaic or multi-node object store was available. These gates remain open.
