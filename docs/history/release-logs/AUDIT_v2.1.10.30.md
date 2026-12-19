# Engineering audit — v2.1.10.30

## Source remediation status

| Regression finding | Source change in .30 |
|---|---|
| Clipped Option 2 polygons rejected by persistence | Fixed: 3–16 vertices accepted; zero-area polygons rejected; review OBB validation remains four-corner |
| Edge-touching OBB export rejected | Retained `.29` inclusive bounds correction |
| Review dirty state remains permanently set | Fixed: transient `local_edited` state |
| Reviewed ZIP rebuilt on every review action | Fixed: explicit stale-aware refresh action |
| Module association missing from detections.csv | Fixed: module_id and module_association columns included |
| OneDrive cloud reparse points rejected as links | Fixed in source: inspect link/junction reparse tags |
| 3+ overlap deduplication KeyError | Retained `.29` stable parallel metadata/index implementation |
| Image ZIP run_id and dataset cache cleanup | Retained `.29` corrections |

## Not claimed complete

- The four test failures listed in the Regression Analysis Report have not been repaired because test-file edits were prohibited.
- No tests or application runtime checks were executed.
- Windows behavior must be accepted on an actual OneDrive-enabled Windows machine.
- Photogrammetry remains deferred.
