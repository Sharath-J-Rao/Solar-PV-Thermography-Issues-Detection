# Solar PV Thermography Detection App v2.1.10.27

## Automatic PV-module association

- Added an optional individual-module polygon layer to Detect & Review.
- Added a Validate Layer action that checks supported vector file, valid CRS, valid polygon geometry, and unique module identities before inference.
- Added spatial association from georeferenced OBBs to module footprints using affine conversion, polygon overlap coverage and centroid containment.
- Ambiguous overlaps remain explicitly ambiguous; unmatched detections remain unmatched.
- Registered Option 2 raw-image detections inherit the module identity from their canonical map detection only when the image registration was accepted.
- Persisted module identity and provenance in SQLite/job results; OBB edits and undo trigger recalculation.
- Added module columns/status to Detect & Review and retained module association details in CSV/JSON, image-detection ZIP records and GeoJSON properties.
- Added optional Fiona installation for Shapefile and GeoPackage; GeoJSON requires no additional vector reader.
- Preserved default module reference dimensions of 2.3 m width × 1.1 m height. Dimensions do not create footprints or distort detector geometry.

## Boundaries

- This increment implements register item 11 only.
- Testing Data was not read, modified or evaluated. No tests were executed, added, removed or edited.
- GitHub publication remains excluded. AI Assistant, AI operations and MCP remain deferred.
