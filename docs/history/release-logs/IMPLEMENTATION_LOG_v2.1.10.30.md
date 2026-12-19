# Implementation log — v2.1.10.30

## Regression Analysis Report remediation (source changes only)

- Allowed valid clipped Option 2 inference polygons with 3–16 vertices to persist, while keeping reviewer-authored OBB validation four-corner. Added a zero-area rejection for malformed clipped footprints.
- Added `module_id` and serialized `module_association` fields to the combined `detections.csv` in the Images ZIP.
- Separated transient `local_edited` state from persisted `edited` metadata to prevent a reloaded saved detection from appearing dirty.
- Removed automatic reviewed-Images-ZIP rebuilds from individual review actions. Added an explicit stale-aware **Refresh Images ZIP** action.
- Changed Windows reparse-point detection to reject symbolic-link/junction path-redirection tags while permitting ordinary OneDrive cloud placeholder tags.
- Retained earlier `.29` corrections for overlapping-detection deduplication, run ID/cache cleanup, inclusive edge bounds and asynchronous reviewed ZIP generation.

## Deliberately not changed

- No test files were edited and no tests were executed, per instruction. The four test regressions listed in the report remain unverified and require a later authorized test-maintenance pass.
- Testing Data was not accessed or modified.
- Photogrammetry (#15) remains paused.
- Future-version items #12, #14, #17 and #18 remain deferred as previously requested, except this increment's narrowly scoped OneDrive compatibility correction needed to resolve the regression report.
