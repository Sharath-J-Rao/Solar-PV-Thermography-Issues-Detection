# Solar PV Thermography Detection App v2.1.10.15

## Sequence 1 — safe detection reconciliation

- Add forward-only schema migration v6 with nullable soft-retirement state and an index for run/asset active-state queries. No detection rows or review events are deleted.
- Reconcile each non-empty authoritative inference snapshot atomically. Detections missing from the new snapshot are retired; previously retired IDs that reappear are reactivated.
- Reject empty asset snapshots and duplicate detection identifiers before reconciliation. Existing duplicate-ID detection protection is retained.
- Keep active detections as the default listing and expose retired rows only through the explicit audit query. Retired records cannot be reviewed/edited.
- Add active/retired/total counts to run lineage and an append-only reconciliation job event.

## Sequence 2 — duplication consolidation

- Centralize list/indexed-map class-name parsing in `config.normalize_dataset_class_names`; preserve training and supervision-specific exception types.
- Consolidate compatible pairwise augmentation source selection and the pair-availability guard for MixUp and CutMix. CopyPaste reuses source selection but keeps its flip-mode path separate.
- Preserve the 41-class taxonomy, all N/S/M/L/X model choices, all seven optimizer choices, dual OBB heads, folder masks and optimizer-step classifier protection.

## Carried forward

- v2.1.10.14 module dimension capture, multiple named dimension sets, persistence and export metadata. Physical dimensions do not alter OBB geometry without calibrated pixel/module association.
- Earlier persistence, worker isolation, backup/restore, ONNX, localization and review-to-training functionality.

## Qualification boundary

No tests were run, edited or added. Static source parsing, JSON parsing, metadata and archive-integrity checks are reported in `VALIDATION_v2.1.10.15.md`. Real database migration acceptance, target Windows/GPU runtime, proprietary sensor radiometry and field accuracy remain open.
