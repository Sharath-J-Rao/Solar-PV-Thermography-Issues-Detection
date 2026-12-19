# Static validation report — v2.1.10.19

## Scope

Static source/package checks only. No training, inference, dataset build, image EXIF round-trip sample, or automated test suite was executed.

| Check | Result |
|---|---|
| Python source files parsed with `ast.parse` (tests excluded) | 35 passed, 0 syntax errors |
| JSON configuration/data files parsed (tests excluded) | 5 passed, 0 parse errors |
| Embedded UI JavaScript syntax (`node --check`) | Passed; 1 embedded script block |
| Existing test inventory vs v2.1.10.18 | 18 files retained; SHA-256 identical |
| Existing tests run/edited/added/removed | None |
| Canonical taxonomy source | 41 configured classes retained |
| Model variants | N/S/M/L/X retained |
| Optimizers | Auto, SGD, Adam, AdamW, NAdam, RAdam, RMSProp retained |
| Launcher/installer versions | `.19` in titles and `APP_VERSION` |
| Project package version | `2.1.10.19` in `pyproject.toml` and `thermoai.__version__` |

## Static checks performed

- Parsed every non-test application `.py` file using Python's AST parser; this does not import modules or execute application logic.
- Parsed non-test `.json` files with the standard JSON parser.
- Extracted the embedded browser script and checked syntax with Node's `--check` option; the script was not executed.
- Compared the 18 existing test files byte-for-byte with the v2.1.10.18 baseline. All hashes match.
- Reviewed version declarations in the Python package, project metadata and all four Windows launcher/installer scripts.
- Reviewed source declarations for the 41-class taxonomy, five YOLO26-OBB variants and seven optimizer choices.

## Explicitly not verified

- No pytest/unittest command was executed, and no test file was changed.
- No Windows machine, the user's `D:\` folders, Run_5.1 checkpoints, CUDA device or Ultralytics runtime was available for this static check.
- No actual user camera EXIF/GPS sample was run through the annotated-image renderer. Metadata validation is implemented in the exporter and runs per image when the ZIP is generated, but this static report does not claim an actual camera round-trip.
- No real Make Dataset build was generated from an orthomosaic and issue GeoJSON.
- No reviewer correction was created through the live GUI and sent into a real training run.
- No `.pt`/ONNX parity, localization accuracy, radiometric reference or site-level precision/recall claim is made.
- ZIP CRC/integrity is reported separately after the release archive is generated.

## Result

Static syntax/configuration checks passed. Runtime/field acceptance remains open as described above.
