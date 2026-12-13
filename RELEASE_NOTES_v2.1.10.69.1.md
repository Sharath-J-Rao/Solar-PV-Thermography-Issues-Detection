# Solar PV Thermography Detection v2.1.10.69.1

## Corner and edge tile retention

This patch fixes Make Dataset rejecting issue-labelled tiles when a source GeoJSON polygon crosses a tile seam or the outer orthomosaic boundary.

- Tile clipping is now geometry-driven and applies to every canonical issue class instead of only four operational classes.
- Valid polygon fragments are clipped to the intersection of the tile's valid source window and the source-raster extent.
- Useful clipped fragments at all four orthomosaic corners and edges remain positive labels with their original class and parent feature ID.
- A clipped fragment needs at least one square source pixel to be emitted. A non-zero fragment below that resolution threshold still marks the tile unsafe rather than silently turning the issue into background.
- If a minimum rotated rectangle extends outside the tile after clipping, the builder uses the clipped polygon's in-bounds axis-aligned bounding rectangle instead of discarding the tile.
- The export manifest records the generic clipping policy and the number of axis-aligned OBB fallbacks.

## Scope and compatibility

- This is an incremental fix on top of v2.1.10.69; the 41-class taxonomy and class IDs are unchanged.
- No change is made to orthomosaic radiometry, pixel resolution, CRS handling, training split logic, or model architecture.
- The build does not invent pixels beyond the orthomosaic. Only visible source pixels are used.

## Verification

The release candidate includes targeted regression tests for class-agnostic seam clipping, all four raster corners, sub-pixel fragments, in-bounds OBB fallback, and an end-to-end Make Dataset corner build. See `VALIDATION_v2.1.10.69.1.md` for CI results.
