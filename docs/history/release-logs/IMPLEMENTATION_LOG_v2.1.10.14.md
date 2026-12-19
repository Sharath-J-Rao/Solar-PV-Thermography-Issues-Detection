# Implementation log — v2.1.10.14

## Scope

This minor increment contains two implementation sequences and carries forward the v2.1.10.12 operational fixes and v2.1.10.13 persistence/lineage implementation. The protected v2.1.10.2 feature baseline remains intact.

## Sequence 1 — Detect & Review module dimension entry

**Files changed:** `thermoai/ui.py`, `thermoai/api.py`

- Added a currently optional checkbox in Detect & Review to enable module dimensions before an inference job starts.
- Added named module dimension sets with physical module length and height in millimetres.
- Added a separate multiple-sets checkbox. Enabling it opens a second set and an Add another module size control; additional sets can be added or removed, up to 20 sets.
- Saved the form state using the existing persistent UI-state mechanism.
- Added client and API validation for finite positive values, 50–10,000 mm bounds, non-empty unique names, exactly one set in single-set mode, and 2–20 sets in multiple-set mode.
- The toggle remains optional in this transition release. It is intended to become compulsory in the final production version, as requested.

## Sequence 2 — Durable inference and export integration

**Files changed:** `thermoai/api.py`, `thermoai/export.py`, `thermoai/ui.py`

- Module dimension settings are included in the persisted inference job request and run configuration, so isolated workers and restart recovery retain them.
- Completed job results and each result asset carry the same dimension profile.
- The active asset details panel shows the selected module dimension context.
- GeoJSON feature properties and top-level metadata carry the module dimension profile; export registry metadata records the same information.
- Review JSON and CSV exports include the module dimension profile.
- Model OBB polygons are not forcibly stretched to nominal module dimensions. Dimensions alone do not establish a pixel-to-module scale. Source image pixel coordinates and validated GeoTIFF affine geometry remain authoritative; this avoids distorting defect geometry.

## Compatibility protected

- Canonical 41-class taxonomy and existing database records.
- YOLO26-OBB one-to-many and one-to-one/NMS-free heads.
- N/S/M/L/X model variants.
- Optimizer choices Auto, SGD, Adam, AdamW, NAdam, RAdam and RMSProp.
- Automatic folder-level supervision and compatible augmentation selection.
- Existing `.pt` and ONNX inference paths, three inference modes, and raw-image-primary Option 2 behavior.

## Tests

No test files were modified, added or removed. The automated test suite was not run, in accordance with the instruction for this work.


## Release consistency follow-up

| File | Change |
|---|---|
| `Launch_SolarPV_Thermography_AI.bat` | Updated launcher title and APP_VERSION to 2.1.10.14. |
| `Launch_Solar_PV_Thermography_Detection_App.bat` | Updated launcher title and APP_VERSION to 2.1.10.14. |
| `Install_Training_Components.bat` | Updated installer title and APP_VERSION to 2.1.10.14. |
| `Install_Advanced_Localization_Components.bat` | Updated installer title and APP_VERSION to 2.1.10.14. |
| `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md` | Recorded the dimension-input and export integration status and its geometry-calibration boundary. |
| `STATUS.md` | Documented the remaining automatic module-footprint calibration requirement. |

No test files were changed, added or removed; no tests were executed.
