# Validation — v2.1.10.40

| Check | Result |
|---|---:|
| Full pytest suite | 215 passed |
| Skipped | 3 |
| Warnings | 88 |
| Focused PDF guidance/API/UI/module tests | 16 passed |
| Browser JavaScript `node --check` | Passed |
| Python `compileall` | Passed |

The three skips are YOLO26-OBB tests requiring optional `ultralytics`; that dependency is unavailable in this environment. Warnings are FastAPI `on_event` deprecations and synthetic-raster georeferencing warnings. This is not a Windows, GPU or real-site production acceptance report.
