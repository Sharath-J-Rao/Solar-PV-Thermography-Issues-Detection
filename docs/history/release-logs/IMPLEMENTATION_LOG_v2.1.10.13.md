# Implementation log — v2.1.10.13

## Scope

Continue the protected application architecture from v2.1.10.2 and previously delivered releases. This increment focuses on production persistence and lineage. Existing detector, training, annotation, localization and inference features are retained.

## Source changes

| File | Change |
|---|---|
| `thermoai/store.py` | Advanced schema version to 5. Added `run_datasets` and `job_events`; backfilled prior training-run dataset links and job lifecycle snapshots; appended lifecycle/progress events transactionally; added run-lineage and event-history readers; implemented idempotent inference-detection upserts with cross-run ID protection and preservation of reviewer status/non-empty notes; validated class index, confidence and finite four-corner OBB geometry; retained CRS/transform/registration provenance. |
| `thermoai/api.py` | Exposed persistent project run-dataset records, job event history, run lineage and persisted detections through the existing API; connected the routes to the shared SQLite store. |
| `thermoai/backup.py` | Carries the guarded backup/restore implementation from v2.1.10.12: checksummed archive validation, bounded streaming, pre-restore snapshot, restore staging and rollback. |
| `thermoai/diagnostics.py` | Carries forward rotating JSON logs and privacy-filtered support-bundle generation from v2.1.10.12. |
| `thermoai/__init__.py`, `pyproject.toml` | Set the package version to `2.1.10.13`. |
| `Launch_SolarPV_Thermography_AI.bat`, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_Training_Components.bat`, `Install_Advanced_Localization_Components.bat` | Synchronize launcher/installer version markers to `2.1.10.13`. |
| `README.md`, `STATUS.md`, `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` | Correct current release metadata and document the v2.1.10.13 persistence scope and remaining gates. |
| `RELEASE_NOTES_v2.1.10.13.md`, `AUDIT_v2.1.10.13.md`, `VALIDATION_v2.1.10.13.md` | Added release-specific change, audit and validation records. |

## Tests

No test file was edited, added or removed. The automated test suite was not executed, per user instruction.
