# Duplication audit — v2.1.10.46

## Summary
A static source review and AST scan were performed after the ten-item implementation batch. No test suite was run.

## Findings and actions
- **API routes:** no duplicate route registrations found among current app and router modules.
- **Identical modules:** no byte-identical Python modules found.
- **Repeated function/method names:** expected repetitions occur across separate classes/nested scopes (`__init__`, `load`, `read_window`, `__call__`, `get_indexes`); these are not duplicate definitions in the same scope.
- **Raster palette conversion:** duplicated palette lookup and masking logic existed in API preview, XYZ tile rendering and annotation overview. Centralized in `thermoai.inference.raster_window_to_rgb()` and all three call sites now use it.
- **Historical documentation:** prior iteration notes moved under `docs/history/release-logs/`; included in ZIP for traceability but excluded from Docker build context.
- **Compatibility shims:** `thermoai/photo_registration.py` and `thermoai/sharpness.py` remain intentionally as lazy import shims for the new plugin module paths; they are not duplicate implementations.

## Remaining duplication/coupling risk
- `api.py` still owns some shared execution closures and is not fully decomposed.
- `store.py` remains a large mixed repository module.
- Some UI logic remains in embedded JS in `thermoai/web/index.html` by design; it is no longer embedded as a Python string.
- Similar utility methods in different persistence and worker classes need domain-level refactoring, not blind deduplication.
