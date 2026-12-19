# Implementation log — v2.1.10.6

## Protected baseline
- Built from delivered v2.1.10.5; retained the v2.1.10.2 feature baseline.
- The 41-class taxonomy is authoritative (model indices 0–40).
- Existing training controls, folder supervision, negative-sample clipping, three inference modes and raw-image-primary Option 2 are preserved.
- The Builder Pack v2.1 audit remains the master outstanding-work reference; its incompatible four-class example was not imported.

## Completed in this stage: review-to-training feedback
- Reused the existing Detect & Review `BoxEditor` / Draw Box control; no second drawing control was added.
- Added one action to register the already-drawn manual OBB as a missed issue.
- Reused the canonical annotation exporter for source-image reading, 1024×1024 tile creation, georeferencing, YOLO-OBB label writing and dataset YAML/manifest output.
- Removed the separate `thermoai/review_dataset.py` exporter to avoid duplicate crop/label/YAML logic.
- Registered reviewed sources as training-only, class-isolated datasets using the existing dataset builder and folder-level supervision. These sources are excluded from validation under both split strategies.
- Added project-wide idempotency by manual annotation ID. Repeat saves reuse the existing sample; class/geometry changes with the same ID are rejected rather than duplicated.
- Made repeat saves idempotent in SQLite so identical requests do not create duplicate review-event history.
- Corrected reviewed sample count reporting.

## Verification performed
- Python compilation for application modules passed.
- Synthetic source-image export created one 1024×1024 tile and one OBB label.
- Repeat submission returned `created=false`; sample count remained 1.
- Reusing the same annotation ID with a changed class was rejected.
- SQLite smoke check retained one review annotation, one manual detection and one review-annotation event after a repeated identical request.
- Full automated tests were not run and no test files were modified, per instruction.

## Remaining Builder Pack audit items
- Persistent job recovery and safe cancellation: partial; in-process jobs are marked interrupted after restart, not resumed.
- Training worker isolation: not implemented; training still runs in the API process.
- ONNX Runtime as the actual Detect & Review backend: not implemented; ONNX export exists, but inference still requires `.pt`.
- Learned-feature registration (LightGlue) and multi-image reconstruction (PyCOLMAP): not implemented.
- Complete validated proprietary sensor adapters (DJI/FLIR/Sentera): pending real sample files, vendor SDK/licence review and reference-output validation.
- Clean-machine Windows deployment/security acceptance: pending.
- External company production connector: deferred until its API contract is supplied.

Severity is intentionally excluded from the product workflow.
