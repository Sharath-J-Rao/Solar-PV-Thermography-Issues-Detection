# Validation — v2.1.10.61.1.3 audit progress snapshot

## Current focused verification

- `python -m compileall -q thermoai`: passed.
- Combined focused selection covering process-tree identity, worker recovery/control/service/runtime, deployment preflight, chunked uploads, hosted mode, hosted binary streaming, backup/restore, training worker selection/control, accelerator reservation and API request injection: **79 passed**.
- Hosted binary streaming subset (including the new guard regression): **15 passed**.
- Python AST parsing: all Python files in the source tree passed.
- Active package/installer/dataset version markers: checked for consistency.
- ZIP CRC/integrity: checked after packaging.

The run emitted existing FastAPI `on_event` deprecation warnings only.

## Previously recorded validations retained as history

- v2.1.10.73 focused non-overlapping selections: **163 passed** (see `VALIDATION_v2.1.10.73.md`).
- v2.1.10.71 audit selection: **106 passed, 2 skipped**; the skipped optional MCP checks require the MCP SDK (see `VALIDATION_v2.1.10.71.md`).

Historical runs are separate and are not represented as a single aggregate test command.

## Not accepted in this environment

- RTX 4090 steady-state training throughput, AMP parity, VRAM utilization and real validation precision/recall.
- Target Windows installer/update/uninstall, native Windows process-tree behavior, CUDA provider parity and restart recovery.
- Real-site thermal precision/recall and unseen-site generalization.
- External MCP SDK/host interoperability.
- 100 GiB production upload soak testing and customer-filesystem COG sizing.
- Multi-node/object-store locking, identity/RBAC/tenant isolation and disaster recovery.

No production GPU, target Windows host, labelled production site, 100 GiB orthomosaic or multi-node object store was available. These gates remain open.
