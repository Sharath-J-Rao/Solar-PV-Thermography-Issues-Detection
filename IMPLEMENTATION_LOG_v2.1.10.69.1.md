# Implementation log - v2.1.10.69.1

## User-reported issue

Make Dataset reported: `Tiles omitted because an issue could not be safely clipped: 26`. Corner-adjacent issue tiles were being discarded rather than used as positive training examples.

## Root cause

The previous `_components_for_tile` policy only allowed partial clipping for four hard-coded operational classes. Other issue classes were treated as unsafe whenever a polygon crossed a tile edge. The builder also rejected polygons that crossed the outer orthomosaic boundary. Finally, a minimum rotated rectangle that extended beyond the tile caused the entire affected tile to be marked unsafe.

## Implementation

1. Replace the class allowlist with geometry-based clipping for all canonical classes.
2. Intersect each source issue polygon with the valid tile/raster extent.
3. Retain meaningful visible fragments (minimum 1 px² for clipped fragments) while preserving source feature ID and class mapping.
4. Keep a tile blocked only when a non-zero clipped fragment cannot be represented at the source resolution; do not block it merely because clipping occurred.
5. When a rotated rectangle overhangs the tile after clipping, use the clipped component's in-bounds axis-aligned bounding box as the YOLO-OBB target.
6. Record clipping and fallback policies/counts in `export_manifest.json`.
7. Add regression coverage for every issue-class family, all four corners, sub-pixel slivers, rotated OBB fallback, and an end-to-end corner dataset build.

## Deliberate safeguards

- No padding pixels are labelled as source imagery.
- No issue class is remapped or merged by this change.
- Tiny non-zero fragments below one square pixel still prevent the affected tile from being silently written as background.
- Adjacent source GeoJSON features retain separate labels and parent identities.
