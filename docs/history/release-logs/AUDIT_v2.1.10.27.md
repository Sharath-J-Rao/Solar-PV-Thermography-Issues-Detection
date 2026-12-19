# Engineering audit — v2.1.10.27

## Register item 11 — automatic module-to-image geometric association

| Workflow layer | Source status | Notes |
|---|---|---|
| Footprint selection | Implemented | Detect & Review optional vector path; separate validation action. |
| GeoJSON reader | Implemented | RFC 7946 defaults to WGS84 when no legacy CRS member is present. |
| Shapefile/GeoPackage reader | Implemented with optional dependency | Fiona installed through `Install_Module_Vector_Components.bat`. |
| Footprint validation | Implemented | Polygon/MultiPolygon, valid nonzero geometry, CRS, finite bounds, unique IDs, regular-file/symlink checks and file-size/feature limits. |
| CRS conversion | Implemented | pyproj transforms footprints to the target orthomosaic CRS. |
| Spatial association | Implemented in source | STRtree candidates, affine pixel-to-map conversion, detection coverage and centroid containment. |
| Ambiguity handling | Implemented | Similar-overlap candidates are not force-assigned. |
| Raw-image association | Implemented in source | Inherits from the canonical map detection only after accepted registration; raw pixels are never treated as map coordinates. |
| SQLite/job persistence | Implemented in source | Module ID and full association record saved in measurement provenance and job result. |
| Review edit/undo | Implemented in source | OBB edit and undo recalculate association from persisted georeferenced detection geometry. |
| UI/review exports | Implemented in source | Module field/status, CSV/JSON, image ZIP records, GeoJSON feature properties. |

## Known acceptance limits

- No application tests were executed and no test files were changed, per user instruction. This report records source integration, not runtime validation.
- Real customer footprint layers, CRS correctness and map alignment have not been verified against site data. Operator-supplied polygons must truly represent individual modules.
- GeoPackage/Shapefile operation requires installing the optional Fiona extra on the target Windows environment. GeoJSON is available through the base dependencies.
- Generated feature-order IDs are explicitly warned in the UI; stable module IDs should be supplied for persistent cross-version identities.
- Association accuracy depends on valid orthomosaic georeferencing and module polygons. It cannot correct an inaccurate source CRS/affine transform.

## Out of scope

- Vendor radiometry, independent Testing Data evaluation, GitHub publication and AI/MCP remain untouched/deferred.
