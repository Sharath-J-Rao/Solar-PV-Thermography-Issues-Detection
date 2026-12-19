# Implementation log — v2.1.10.15

## Sequence 1 — detection persistence safety

| File | Change |
|---|---|
| `thermoai/store.py` | Added forward-only schema v6 soft-retirement field/index; reconcile authoritative inference snapshots without deleting detections or review history; reject empty asset snapshots; expose active/retired listings; prevent edits to retired rows; add active/retired lineage counts and a reconciliation job event. |
| `thermoai/api.py` | Added `include_retired` query parameter to the existing detections route; default remains active-only. |

## Sequence 2 — duplication audit and consolidation

| File | Change |
|---|---|
| `thermoai/config.py` | Added shared list/indexed-map class-name normalization with contiguous-index, uniqueness and declared-count validation. |
| `thermoai/training.py` | Replaced duplicate YAML class-name parsing with the shared config helper while retaining `TrainingDataError`. |
| `thermoai/supervision.py` | Replaced duplicate YAML class-name parsing with the shared helper while retaining `SupervisionManifestError`. |
| `thermoai/folder_supervision.py` | Consolidated pairwise compatible source selection and MixUp/CutMix availability checks; preserved CopyPaste flip-mode behaviour. |
| `DUPLICATION_AUDIT_v2.1.10.15.md` | Added application-wide duplicate candidate inventory and decisions. |

## Release consistency

| File | Change |
|---|---|
| `thermoai/__init__.py`, `pyproject.toml`, `thermoai/ui.py`, `thermoai/dataset_builder.py` | Updated active application version metadata and generated dataset header to 2.1.10.15. |
| Four `.bat` launcher/installer files | Updated title and `APP_VERSION` to 2.1.10.15. |
| `README.md`, `STATUS.md`, `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` | Updated current release summary and outstanding register. |
| `RELEASE_NOTES_v2.1.10.15.md`, `AUDIT_v2.1.10.15.md`, `VALIDATION_v2.1.10.15.md` | Added release and audit documentation. |

## Protected files

- No files under `tests/` were modified.
- No test suite or test command was run.
- Existing `.pt` and ONNX inference code, model-size choices, optimizer choices, supervision masks, detection geometry and module-dimension workflow were not replaced.
