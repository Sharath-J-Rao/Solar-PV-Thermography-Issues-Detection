# v2.1.9.8 — Sensehawk-style GeoJSON inference export

- Added a GeoJSON action to Detect & Review.
- Exports a standard WGS84 GeoJSON FeatureCollection with one Polygon feature per reviewed orthomosaic detection.
- Polygon vertices are transformed from original raster pixels using the server-stored affine transform and CRS.
- Compact properties: detection UID, canonical class ID/name/display name, confidence, review status, optional severity, and source image filename.
- Current review edits and manual boxes are included.
- Raw-image results remain in image-pixel coordinates and are deliberately excluded from GeoJSON rather than assigned false geographic locations.
- Rings are closed and oriented according to the GeoJSON right-hand rule; invalid/out-of-bounds polygons are rejected, not clipped.

No tests were written, modified, or run. Static syntax/archive checks only.
