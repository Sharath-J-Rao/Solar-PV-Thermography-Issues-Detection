# Release Notes — Solar PV Thermography AI v2.1.9.1

Minor patch to the v2.1.9 application.

## Changes

- All 41 configured QC classes are immediately visible in the Annotate class list and in Detect & Review and Label Inspector selectors. Human-readable names are shown; stable model indices 0–40 remain unchanged.
- Annotation overlays, class tallies, Label Inspector dropdowns/overlays, Detect & Review boxes, filters, legend, review table and JSON/CSV review exports show configured display names.
- The Label Inspector reads display names from `classes_mapping.json`, falls back to the full configured QC taxonomy for older datasets, and can recover class indices from the mapping file when `data.yaml` is missing or unreadable.
- Detection API responses and GeoJSON/image-JSON exports carry both stable internal class keys and human-readable `class_display_name` values, plus stable class IDs.
- When the final annotation is removed and Save is confirmed, the image and its label file are removed from the active dataset, along with related world-file sidecars. The original label is retained under `_label_backups` when one exists. The deleted image is not converted into a background sample.
- Raw YOLO `.txt` labels continue to use numeric model indices, as required by the format. This does not affect the class names shown in the interface.

## Compatibility

The 41 classes and their stable IDs, internal class keys, model indices, dataset YAML order, checkpoints and weights remain unchanged. No model class is renumbered or renamed.
