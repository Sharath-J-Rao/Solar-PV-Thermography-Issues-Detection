# Engineering audit — v2.1.10.25

## Source-level status

| Area | Status | Evidence / limitation |
|---|---|---|
| Class reclassification + OBB persistence | Implemented in source | SQLite update, result snapshot synchronization, append-only history and undo smoke-checked. |
| False-positive exclusion + undo | Implemented in source | v8 migration and soft exclusion state; excluded from ordinary exports without deleting the record. |
| Reviewed annotated image ZIP | Implemented in source | Rebuild endpoint uses persisted image evidence; requires a new inference run on this version to retain source evidence. |
| TIFF-to-JPEG metadata | Implemented in source | Transferable camera metadata copied/verified; TIFF-only offsets remain source-inventory data. Representative vendor files still required. |
| Global Settings shortcut | Implemented in source | Titlebar gear opens the existing Settings workspace. Browser testing across real screen sizes remains pending. |
| Testing data folder | Selector implemented | Saved independently from training input. Evaluation engine and permanent metrics store remain pending. |
| Module dimensions | Implemented in source | Width 2.3 m × height 1.1 m default; legacy mm compatibility. Not a calibration/association algorithm. |
| AI Assistant / AI operations / MCP | Deferred | Intentionally not started. |

## Important operational boundaries

- `excluded` means omit the detection from downstream GeoJSON and reviewed image ZIPs; it does not delete the inference detection or review events.
- Review CSV/JSON retain excluded records with an `excluded` column for audit traceability.
- The image ZIP refresh endpoint requires persisted source-image evidence; older completed jobs from before this release may only have the original ZIP and cannot be fully regenerated from absent source-evidence metadata.
- TIFF technical storage tags such as strip/tile offsets are not copied as JPEG metadata. The source image remains archived unchanged and its complete metadata inventory is retained.
- `TestingDataFolder` is a selector only; it does not yet trigger training or evaluation.
- External device, Windows, GPU, camera vendor and field-quality checks require the target environments and representative data.
