# Solar PV Thermography Detection v2.1.10.69.1

## Corner and edge tile retention

This patch fixes Make Dataset rejecting issue-labelled tiles when a source GeoJSON polygon crosses a tile seam or the outer orthomosaic boundary.

- Tile clipping is now geometry-driven and applies to every canonical issue class instead of only four operational classes.
- Complete issue polygons are preserved when they fit within the source raster and selected tile. Internal tile seams never create half-object labels; clipping is limited to genuine orthomosaic-edge truncation.
- Useful visible fragments at true orthomosaic boundaries remain positive labels with their original class and parent feature ID; corner-adjacent issues wholly inside the raster remain complete.
- A true orthomosaic-edge fragment needs at least one square source pixel to be emitted. A non-zero sub-pixel fragment still marks the tile unsafe.
- If a minimum rotated rectangle extends outside the tile after clipping, the builder uses the clipped polygon's in-bounds axis-aligned bounding rectangle instead of discarding the tile.
- The export manifest records the generic clipping policy and the number of axis-aligned OBB fallbacks.

## Scope and compatibility

- This is an incremental fix on top of v2.1.10.69; the 41-class taxonomy and class IDs are unchanged.
- No change is made to orthomosaic radiometry, pixel resolution, CRS handling, training split logic, or model architecture.
- The build does not invent pixels beyond the orthomosaic. Only visible source pixels are used, and complete in-raster issues are not split at internal tile seams.

## Verification

The release candidate includes targeted regression tests for class-agnostic seam clipping, all four raster corners, sub-pixel fragments, in-bounds OBB fallback, and an end-to-end Make Dataset corner build. See `VALIDATION_v2.1.10.69.1.md` for the platform-by-platform CI results and known baseline failures.
