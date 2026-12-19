# Validation — v2.1.10.6

- `python -m compileall` on `thermoai`: passed.
- Synthetic review export from a PNG image: passed; one 1024×1024 tile, one OBB label, 41-class YAML.
- Repeat save using the same manual annotation ID: passed; existing sample reused, no second data.yaml.
- Same annotation ID with a different class: rejected.
- SQLite persistence smoke check: passed; one review annotation, one manual detection and one event after identical repeat submission.
- Full automated test suite: intentionally not run. Tests were not modified.
- Windows GUI/GPU and field/site validation: not performed in this environment.
