# SolarPV v2.1.10.68

## Logical defect identity across training tiles and inference

This release extends the `.67` dataset-preparation work so source defects split across tiles remain traceable as one parent defect in dataset metadata and are consolidated into one logical detection during orthomosaic inference for the configured tile-spanning classes.

### Make Dataset

- Each tile OBB fragment stores its parent GeoJSON feature ID in `export_manifest.json`.
- `logical_defect_groups` lists each source defect and all emitted tile fragments, with tile/image/label paths, class names, fragment index, seam-clipping flag and local normalized polygon.
- The standard YOLO OBB text-label schema remains unchanged. Parent IDs are metadata and are not appended to label rows.
- The grayscale mirror keeps the parent-group metadata and updates renamed image/label paths.

### Inference

- After normal overlap duplicate suppression, class-aware stitching reconstructs adjacent fragments for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation.
- Stitching requires same class, different source tiles, compatible major-axis orientation and a class-specific maximum gap.
- A logical cluster cannot contain multiple detections from the same tile, which helps avoid merging separate same-tile objects.
- One consolidated OBB is exported with a stable logical defect ID, fragment count and contributing tile IDs.
- Confidence remains the maximum member confidence; it is not artificially increased.
- Other classes are unchanged.

### Retained behavior

- PNG remains the only Make Dataset crop format.
- `.67` technology-balanced source-folder holdout, grayscale mirror, `_gray` naming, already-grayscale byte-copy, palette conversion, batch size 8 and thermal-safe HSV defaults are retained.

### Important limitation

Standard YOLO-OBB learns per-image local objects and does not learn cross-image identity from a shared ID in a text label. Parent IDs are retained as dataset metadata; inference uses conservative geometric reconstruction. Site layout/string membership can further improve grouping when trusted table/string geometry is available.
