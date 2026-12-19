# Release notes — v2.1.10.30

## Regression Analysis Report remediation

- Fixed persistence of clipped Option 2 polygons (3–16 vertices) with zero-area validation.
- Restored module association fields in the combined Images ZIP `detections.csv`.
- Fixed review dirty-state tracking by separating saved and unsaved edit flags.
- Made reviewed Images ZIP regeneration explicit instead of rebuilding on every review action.
- Refined Windows reparse-tag checks to avoid rejecting normal OneDrive cloud placeholders while still rejecting symlinks and junctions.

No tests were run or modified. Testing Data was not accessed. Photogrammetry remains deferred.
