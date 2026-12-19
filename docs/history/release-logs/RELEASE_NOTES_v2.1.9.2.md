# Solar PV Thermography Detection App v2.1.9.2

## Canonical taxonomy consolidation

- `config/classes.json` is the sole authoritative taxonomy for all 41 classes, stable IDs, model indices, display names and colors.
- Removed the duplicate `config/annotation_classes.json` file and annotation-specific compatibility mapping functions.
- Label Inspector reads only the canonical mapping for display names and colors; dataset `data.yaml` is validated against canonical internal class keys and cannot override the taxonomy.
- Annotation and Make Dataset build their full 41-class `data.yaml` from the canonical taxonomy. They no longer generate `classes_mapping.json`.
- Training metadata stores canonical taxonomy hash/profile/schema metadata, not duplicated per-model class mapping files.
- Detect & Review, inference responses, CSV/JSON/GeoJSON/image-JSON exports and annotation manifests use the canonical display name and stable class ID.
- Legacy `classes_mapping.json` and per-model `_classes.json` sidecars are neither read nor written. Existing user files are left untouched.
- YOLO label files retain numeric indices 0–40. No model class has been renumbered.

## Product branding

- Updated the browser title/header, FastAPI title, launcher/installer console titles and messages, default app settings, and current README to **Solar PV Thermography Detection App**.
- Internal module names, package name, launcher filenames, and API routes are intentionally unchanged.

## Compatibility

Datasets whose `data.yaml` does not exactly match the canonical 41-class index order are rejected by Label Inspector/training validation rather than guessed through legacy mappings. Regenerate those datasets with this version before editing or training.

## Validation record

No tests were written, edited, or run. Source inspection and package-content review only; Windows GUI and model training have not been run in this environment.
