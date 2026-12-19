# Engineering audit — v2.1.10.19

## Executive result

The five requested production-integration workstreams and the stale virtual-dataset path recovery are implemented in source. This is a source/package audit with static-only checks. It is not a claim that the application is production-certified or that the runtime behavior has been tested on the user's Windows/GPU environment.

## Key findings resolved in this increment

| Area | Finding | Resolution |
|---|---|---|
| Detected-image export | `.18` provided original-image export but no separate rendered OBB image set. | Added `annotated_images/`, metadata inventory and separate OBB annotation sidecars; API result surfaces the download action. |
| Image metadata | Re-encoding can silently strip EXIF/GPS. | Original image bytes are preserved exactly. Annotated JPEG/PNG files carry and compare standard EXIF main/nested IFDs, GPS, ICC and XMP; TIFF-specific tags are retained in the inventory. |
| Detection identity | Map deduplication could lose raw-frame observation identity. | Source-frame IDs are propagated through registration; deduplicated map records keep aliases. |
| Persistence reconciliation | Empty or failed assets could be mistaken for successful empty results. | Failed assets are protected from retirement; stale rows are soft-retired, not deleted; review history stays intact. |
| Make Dataset | Per-tile contrast stretching, limited band/palette handling and partially published output. | Reuse inference reader/range; staged generation; structural YAML/PNG/OBB manifest gate before promotion. |
| Review feedback | The user needed reviewer missed issues available to later training without a competing dataset builder. | Existing annotation exporter and virtual dataset builder are reused; server-owned review folder datasets are added training-only. |
| Training path 422 | Legacy client requests could reference an expired `virtual_merge_.../data.yaml`; cleanup could also remove a path referenced by another retry/recovery job. | Normalize legacy requests to real source parent before creating the worker; repeat in recovered worker; rebuild fresh run-owned merge; protect cache paths referenced by retryable jobs. |
| Duplication | Repeated parsing/augmentation logic. | Keep `.15` shared parser and compatible augmentation mixin. Other similar methods with different contracts remain distinct. |

## Protected features reviewed for retention

- Canonical 41-class taxonomy with indices `0..40`.
- YOLO26-OBB N/S/M/L/X variants.
- Optimizer choices `auto`, SGD, Adam, AdamW, NAdam, RAdam and RMSProp.
- Automatic folder-level class supervision, both OBB training heads, compatible Mosaic/MixUp/CutMix and optimizer-step row/state protection remain in the source.
- Both split strategies; Negative Samples handling; existing annotation/OBB drawing workflow; three inference modes.
- Option 2 remains raw-image-primary; orthomosaic detections are gap-fill only. Unregistered results remain in image coordinates.
- Make Dataset keeps all 41 canonical class names. The optional Hotspot mapping includes exactly ten configured source classes and explicitly excludes Coldspot.
- v2.1.10.14 module-dimension input remains optional in this transitional release, supports multiple named sets and is carried into inference metadata. It does not automatically resize OBBs absent a calibrated pixel-to-module association.
- Severity remains excluded.

## Training 422 root cause and new behavior

The legacy UI sent the temporary `cache/datasets/virtual_merge_.../data.yaml` as the only training source. Automatic cleanup could remove that cache after the preview/run, leaving the old request path dangling. The current API used that path as if it were the durable dataset source and returned 422 before starting the trainer.

Current `.19` behavior:

1. New GUI clients send `dataset_parent` (the real dataset folder), never the temporary preview YAML.
2. The server returns and stores `source_parent` during Scan & Prepare.
3. Legacy app-owned `virtual_merge_.../data.yaml` requests are normalized before the worker/job is created. The source parent is recovered from the persisted preparation summary only after validating the source directory and its dataset YAML files.
4. The worker repeats this normalization for old queued/restarted contexts and makes a new per-run virtual merge.
5. Cache cleanup checks other retryable job records. Referenced caches are preserved; if job references cannot be checked, cleanup is deferred.
6. If there is insufficient source metadata to recover the original dataset path, the server returns a clear 422 telling the user to select the real Datasets folder and click Scan & Prepare. It does not guess a directory.

Run_5.1 checkpoint files are outside this workflow. This change does not delete, rename, move or overwrite `.pt` files. Their presence on `D:\` is unverified from this environment.

## Remaining production gaps

1. **Persistence acceptance:** migrate representative real application databases from earlier releases; verify no rows/review events/lineage are lost; exercise large database backup/restore and restart recovery on Windows.
2. **Make Dataset acceptance:** build from representative multi-band/palette GeoTIFFs and real issue GeoJSON; compare tile pixels and labels against source annotations; verify 41 class rows and training consumption.
3. **Review workflow acceptance:** run GUI Draw Box → save missed issue → Scan & Prepare with inclusion enabled → training-only manifest and lineage; confirm review data never enters validation.
4. **Image metadata acceptance:** round-trip representative DJI/FLIR JPEG/TIFF including vendor EXIF/XMP tags and GPS. For rendered PNG copies, EXIF/GPS values are embedded and checked; non-EXIF TIFF container tags are recorded in the inventory because PNG cannot represent arbitrary TIFF container tags.
5. **Inference/model acceptance:** `.pt`/ONNX numerical parity, CPU/CUDA provider behavior, OBB geometry and all inference modes on target hardware.
6. **Localization:** LightGlue and PyCOLMAP on native Windows/CUDA; camera calibration and absolute control-point validation.
7. **Sensor adapters:** real DJI/FLIR/Sentera radiometric samples plus vendor reference temperatures.
8. **Windows deployment/security:** clean-machine install, process lifecycle, filesystem/API security review, dependency licensing.
9. **Field accuracy:** real site precision/recall, missed issue analysis, localization error and runtime/throughput.
10. **GitHub source publication:** resolved after this audit; v2.1.10.19 source tree was committed to the repository `main` branch on 2026-12-11.

## Test policy

No tests were executed, edited, added, removed or rewritten. The 18 existing test files are byte-for-byte identical to the `.18` baseline. Static AST/JSON/embedded-JavaScript checks and ZIP integrity are recorded in `VALIDATION_v2.1.10.19.md`.
