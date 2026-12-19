# v2.1.8 — permanent path and training installer correction

## Root cause

The v2.1.7 launcher trusted any non-empty text read from `last_installation_path.txt`. A value such as `ECHO is off` was treated as a relative directory, and CMD/Python resolved it below the extracted application directory. This produced a cache path containing `...\SolarPV_Thermography_AI_v2.1.7\ECHO is off\cache\datasets`.

## Changes

- Added `Resolve_Application_Folder.ps1`. It accepts only drive-qualified absolute paths or complete UNC paths; it rejects relative strings such as `ECHO is off`.
- The resolver prefers a valid Global Settings shared path, then the version-scoped path, then the legacy path, and otherwise uses the exact fallback path supplied by the user.
- Invalid saved values are logged to `%LOCALAPPDATA%\SolarPV_Thermography_AI\path_resolution.log` rather than being used as directory names.
- Both launcher and training installer use the same resolver and persist the same selected path.
- Added a clearer in-app error instructing the user to run `Install_Training_Components.bat` once when Ultralytics is absent.
- Training installer now reports its target environment and retains a dedicated installation log.

## Training requirement

The app runtime extra does not include PyTorch/Ultralytics. The training extra must be installed once into the exact same `<Files>\venv` used by the app. Run the included installer and restart the app before training.

No test files were modified and no tests were run.
