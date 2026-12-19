# Implementation log — v2.1.10.68

## Scope

Follow-up to the v2.1.10.67 dataset-preparation release. Adds explicit parent-defect identity metadata to tiled training data and class-aware reconstruction of configured tile-spanning issue detections during orthomosaic inference.

## Implemented

1. Added `thermoai.defect_stitching` as the shared policy/service for tile-spanning logical defect classes and training-manifest parent identity.
2. Make Dataset records a `parent_defect_id` for every per-tile OBB fragment, including source/training class, tile ID, fragment index, clipping status and normalized tile-local polygon coordinates.
3. The export manifest now includes `logical_defect_groups`, mapping every source GeoJSON feature to its emitted tile fragments. Grayscale mirror generation preserves these groups while rewriting image/label paths.
4. Orthomosaic inference first performs ordinary cross-tile duplicate suppression, then applies conservative class-aware stitching to adjacent same-class detections for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation.
5. Stitch candidates must originate from different tiles, have compatible major-axis orientation and fall within class-specific gap limits. Clusters cannot contain two detections from the same tile, and different classes are never combined.
6. A stitched result is represented by one minimum rotated rectangle around the grouped footprint. Confidence is not increased; the maximum member score is preserved.
7. Added `logical_defect_id`, `stitched_fragment_count`, source tile provenance and stitch method to detection results and GeoJSON/image JSON output.
8. Ordinary classes and same-tile detections remain unchanged. PNG crop output and all `.67` holdout/grayscale behavior are preserved.

## Model-training boundary

Standard YOLO-OBB labels do not support cross-image object identity supervision. The Make Dataset manifest therefore preserves the shared parent identity for dataset audit/validation, while inference performs the logical grouping after tile prediction. The model continues to learn local class/OBB appearance from each tile fragment. The grouped result is a conservative geometry-based reconstruction, not a guarantee of semantic row/string membership where no module/string layout is available.

## Validation

See `VALIDATION_v2.1.10.68.md`. Focused regression tests cover all four classes, source-tile uniqueness, class separation, gap/orientation guards, parent-feature metadata and the existing Make Dataset/grayscale/inference/export paths.
