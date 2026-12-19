# Application duplication audit — v2.1.10.19

## Scope and approach

The audit looks for duplicated responsibilities rather than merging every repeated identifier. Two functions with the same name are not duplicates when their contracts, data source, side effects or runtime backend differ. Tests were not run or changed.

## Consolidations retained

| Concern | Consolidated implementation | Files | Why |
|---|---|---|---|
| Dataset YAML class-name normalization | `config.normalize_dataset_class_names` | `config.py`, `training.py`, `supervision.py` | One canonical name/index normalization rule, with domain-specific exception wrapping at the callers. |
| Compatible pair augmentation selection | `_CompatiblePairSource` and `_CompatiblePairAugmentation` | `folder_supervision.py` | MixUp/CutMix share source selection and pair-count safeguards. |
| CopyPaste augmentation source selection | `_CompatiblePairSource` reused by `_CompatibleCopyPaste` | `folder_supervision.py` | MixUp-mode CopyPaste uses the same compatibility filter; flip mode remains unaffected. |
| Image conversion for Make Dataset | Inference reader/converter reused | `dataset_builder.py`, `inference.py` | Guarantees consistent asset-wide value range, palette behavior and band policy. |
| Dataset source-parent recovery | `infer_dataset_parent_from_prepared_summary` plus API request normalizer | `training.py`, `api.py`, `ui.py` | Avoids separate stale-path recovery implementations in launch and worker code; worker repeats the same helper for restart safety. |

## Intentionally retained separate implementations

| Similar methods | Retained because |
|---|---|
| PyTorch and ONNX `predict_batch` | Different runtime/session objects, tensor layouts, output decoding and provider lifecycle. One generic backend would obscure important conversion/shape constraints. |
| `SettingsStore`, `UIStateStore`, `SQLiteStore` read/write methods | Different persistence backends, serialization contracts, backup/restore rules and concurrency boundaries. |
| API router `fail()`/error translation wrappers | Their exception mapping and HTTP status semantics are endpoint-specific. |
| Annotation and Label Inspector routers | Annotation mutation/review contracts differ from dataset-label inspection/editing contracts. |
| `CopyPaste` flip-mode path vs pair-mix path | Flip mode transforms a single source image; forcing a second compatible sample would change semantics and skip a valid augmentation. |
| Model variant and optimizer configuration | These are selections and policy declarations, not duplicate implementations. Keep one source of truth while retaining all five variants and seven optimizers. |

## Remaining duplication review

- Continue identifying duplicated export metadata schemas as more output formats are added.
- Continue auditing API request/response schemas against UI usage when new workflows are added.
- Before any future consolidation, capture the actual data contract and mutation semantics; do not merge based only on function names.

## Result

No additional broad refactor is justified in this increment. The meaningful repeated parser/augmentation logic was already consolidated in `.15` and is preserved here; image conversion and legacy dataset recovery now reuse central paths. The remaining name similarities are intentional adapters with distinct contracts.
