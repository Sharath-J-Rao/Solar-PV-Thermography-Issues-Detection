# Validation report — v2.1.10.14

## Static checks performed

- Python syntax compilation: **35 application Python files passed** using Python's built-in `compile()`; modules were parsed but not imported or executed. Test modules were excluded.
- JSON parsing: **5 configuration/schema files passed**.
- `pyproject.toml`: parsed successfully; project version is **2.1.10.14**.
- Embedded browser JavaScript: **passed** with `node --check` on the JavaScript extracted from `thermoai/ui.py`.
- Release metadata: all four launchers/installers carry version **2.1.10.14**.
- Test preservation: all **18 existing test files** are byte-for-byte identical to the v2.1.10.13 source tree.
- Automated tests: **not run**. No test files were edited, added or removed.

## Protected training contract checked by source inspection

- Model variants remain generated from N/S/M/L/X.
- Optimizer choices remain Auto, SGD, Adam, AdamW, NAdam, RAdam and RMSProp.
- Folder-level known-class masks still flow through `FolderMaskedOBBLoss` using the pinned `E2ELoss` wrapper for both OBB heads.
- Optimizer protection remains at `optimizer_step()` and restores inactive classifier parameter rows plus optimizer-state tensors matching parameter shape.

## Not performed

- No unit, integration, GUI, API, migration or regression tests were run.
- No Windows clean-machine, CUDA, real `.pt`, ONNX parity or vendor radiometry runtime checks were performed.
- No real-site accuracy or camera/module calibration benchmark was performed.
- Module dimensions are carried as validated context; OBB polygons are not altered without validated module-to-image calibration and association.

## Release qualification

This package is statically checked only. It is not certified defect-free or production-ready. Production qualification gates remain listed in `AUDIT_v2.1.10.14.md`.
