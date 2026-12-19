# Implementation log — v2.1.10.27

## Scope

Implemented register item 11 only: automatic module-to-image/detection geometric association. No other pending implementation was started.

## Pipeline

1. Detect & Review accepts a vector footprint path and exposes a separate validation action.
2. GeoJSON, GeoPackage and Shapefile are parsed; GeoPackage/Shapefile use the optional Fiona vector extra.
3. Each module feature must be a valid non-empty Polygon or MultiPolygon, use a declared/source-defined CRS, and have a unique identity (module_id/module_uid/other known ID, feature ID, or explicitly warned feature-order fallback).
4. The footprint catalog is transformed into the orthomosaic CRS and indexed with STRtree. The catalog is cached using source-file/sidecar size and modification-time fingerprints, including the target CRS.
5. Each georeferenced detection's source-pixel polygon is converted through the orthomosaic affine transform. Module overlap coverage and centroid containment determine a match. Similar-overlap candidates are marked ambiguous; no nearest-feature guess is made.
6. In Option 2, raw-image evidence inherits the canonical map detection association only after the existing image-registration pipeline has accepted the map correspondence. Unregistered raw detections stay pixel-only and do not receive module identities.
7. Association metadata is retained in the completed job result and SQLite measurement provenance. Review OBB edits and undo recalculate and persist the association.
8. Detect & Review, CSV/JSON review downloads, image-detection ZIP annotation records and GeoJSON feature properties carry module ID/status/overlap metadata.

## Reliability behaviour

- Invalid footprint input is rejected during preflight before inference starts.
- If the vector source becomes unavailable or cannot be transformed after preflight, inference results remain valid and module association is recorded as an error; optional association failure does not discard model detections.
- Missing CRS, invalid geometry, duplicate IDs, symbolic links, oversized files and unsupported vector formats are rejected.
- Module dimensions remain reference metadata only. Default values are 2.3 m width × 1.1 m height. No geometry is fabricated from dimensions, and detector OBB vertices are not altered by association.

## Exclusions

- Register item 16 (vendor radiometric adapters) was not implemented, per current direction.
- Independent test-set evaluation was not touched. Testing Data was not read, edited or evaluated.
- No test files were changed and no test suite or application runtime tests were executed.
- GitHub publication is excluded. AI Assistant/provider connection, AI-controlled operations and MCP remain deferred until last.
