# Validation report — v2.1.10.15

## Static checks performed

- Python AST parsing: **53 files passed** (application source and existing test-source files parsed only; none were imported or executed).
- JSON parsing: **5 files passed**.
- `pyproject.toml` parsed and project version confirmed as **2.1.10.15**.
- `thermoai.__version__` and the live UI, dataset-builder comment, launchers and installers were checked for consistent **2.1.10.15** metadata.
- Existing test files: **18 files byte-for-byte unchanged** compared with v2.1.10.14.
- Source review confirmed migration v6 is forward-only and adds a nullable retirement column/index; it does not drop or rewrite detection/review tables.
- Source review confirmed the empty-snapshot guard executes before the database transaction/reconciliation path and duplicate detection identifiers are rejected before being added to the reconciliation set.
- Source review confirmed active detections are the default API view and retired detections require the explicit `include_retired` audit option.

## Explicitly not performed

- No pytest/unittest command was run.
- No tests were added, removed or modified.
- No application runtime or GUI was launched.
- No SQLite migration was executed against production/prior-version customer databases.
- No YOLO26 training/inference, CUDA, ONNX parity, localization native dependency or sensor radiometry runtime was executed.
- No Windows clean-machine installation was performed.

## Qualification boundary

These results establish source syntax/metadata/package consistency only. They do not certify runtime correctness, database disaster recovery, Windows/CUDA compatibility, radiometric accuracy or real-site detection/localization accuracy. Those items remain open in `AUDIT_v2.1.10.15.md`.

## Additional protected-feature source checks

- YOLO26-OBB variant declaration still includes **N/S/M/L/X**.
- Settings optimizer list still includes **Auto (`auto`), SGD, Adam, AdamW, NAdam, RAdam and RMSProp**.
- Folder-masked criterion is still wrapped by `E2ELoss`; classifier projection discovery still covers `cv3` and `one2one_cv3`.
- Optimizer-step source still snapshots/restores inactive classifier rows and same-shaped optimizer-state tensors.
- Make Dataset remapping set is exactly the ten requested source labels; `coldspot` is not a member.
- Store `SCHEMA_VERSION` constant is synchronized to **6**.

These are source/configuration inspections only, not runtime training checks.
