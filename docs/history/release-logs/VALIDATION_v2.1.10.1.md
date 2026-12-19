# v2.1.10.1 validation record

## Static checks
- Runtime-facing version strings, Python package metadata, launcher and training-installer version were updated to `2.1.10.1`.
- All Python modules were compiled with the container Python interpreter (Python 3.13.5). The target customer environment remains Python 3.10.10; that Windows interpreter was not available here.
- Embedded JavaScript extracted from the actual rendered browser UI was checked with Node.js syntax validation.
- The dataset summary table was checked for consistent column counts after adding the split column.
- Focused synthetic checks covered image-level splitting, whole-source-folder separation, class-coverage protection and the safe-failure path when no whole-folder holdout can preserve training class coverage.
- Test files were not modified and the full automated test suite was not executed.
- ZIP central-directory integrity was checked after packaging.

## Not performed
- No real dataset was prepared, no training epochs were run, and no GPU/Windows runtime training was claimed.
- No H30T/H20T calibration/registration accuracy validation was performed in this increment.
- The Negative Samples region-crop editor and the optional LightGlue/PyCOLMAP localization enhancements are not included.
