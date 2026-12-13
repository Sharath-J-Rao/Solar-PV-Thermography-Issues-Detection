# Implementation log - v2.1.10.69.1

## User-reported issue

Make Dataset reported: `Tiles omitted because an issue could not be safely clipped: 26`. Corner-adjacent issue tiles were being discarded rather than used as positive training examples.

## Root cause

The previous `_components_for_tile` policy only allowed partial clipping for four hard-coded operational classes. Other issue classes were treated as unsafe whenever a polygon crossed a tile edge. The builder also rejected polygons that crossed the outer orthomosaic boundary. Finally, a minimum rotated rectangle that extended beyond the tile caused the entire affected tile to be marked unsafe.

## Implementation

1. Remove the class allowlist; every canonical class follows the same complete-object policy.
2. Preserve the whole issue polygon when it is fully inside the raster and a tile covers it; clip only when the actual orthomosaic edge truncates the source geometry.
3. Retain meaningful visible fragments (minimum 1 px²) only for true orthomosaic-edge truncation, preserving source feature ID and class mapping.
4. Do not create half-object labels at internal tile seams. If a tile sees only part of a complete in-raster issue, mark that tile unsafe so the overlapping tile containing the complete issue can provide the positive example.
5. When a rotated rectangle overhangs the tile, use the complete/clipped component's in-bounds axis-aligned bounding box as the YOLO-OBB target.
6. Record clipping and fallback policies/counts in `export_manifest.json`.
7. Add regression coverage for every issue-class family, all four true raster corners, one-table-inward complete objects, internal-seam no-half-label behavior, sub-pixel slivers, rotated OBB fallback, and an end-to-end corner dataset build.

## Deliberate safeguards

- No padding pixels are labelled as source imagery.
- No issue class is remapped or merged by this change.
- Tiny non-zero fragments below one square pixel still prevent the affected tile from being silently written as background.
- Adjacent source GeoJSON features retain separate labels and parent identities.
