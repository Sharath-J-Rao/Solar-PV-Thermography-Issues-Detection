# Validation — v2.1.10.61.1.2 audit progress snapshot

## Current focused verification

- `python -m compileall -q thermoai`: passed.
- Process-tree/recovery/training/inference worker regressions: **41 passed**.
- Combined current focused selection covering process lifecycle, job recovery, worker control/service/runtime isolation, deployment preflight, hosted uploads, hosted mode, backup/restore, accelerator reservation and API request injection: **78 passed**.
- Python source AST parsing: all **146** Python files passed.
- Active package/installer/dataset version markers: checked for consistency.
- ZIP CRC/integrity: checked after packaging.

The test run emitted only existing FastAPI `on_event` deprecation warnings.

## Previously recorded validations retained as history

- v2.1.10.73 focused non-overlapping selections: **163 passed** (see `VALIDATION_v2.1.10.73.md`).
- v2.1.10.71 audit selection: **106 passed, 2 skipped**; the skipped optional MCP tests require the MCP SDK (see `VALIDATION_v2.1.10.71.md`).

These are separate historical runs, not one aggregate test command.

## Not accepted in this environment

- RTX 4090 steady-state throughput, AMP parity, VRAM utilization and real validation precision/recall.
- Target Windows installer/update/uninstall, native Windows process-tree behavior, CUDA provider parity and restart recovery.
- Real-site thermal precision/recall and unseen-site generalization.
- External MCP SDK/host interoperability.
- 100 GiB production upload soak testing and customer-filesystem COG sizing.
- Multi-node/object-store locking and disaster recovery.

No production GPU, target Windows host, labelled production site, 100 GiB orthomosaic or multi-node object store was available. These gates remain open.
