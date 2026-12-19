# Solar PV Thermography Detection App v2.1.10.10

## Advanced image localization
- Preserves the SIFT-first matcher and existing POS-guided / coarse-to-fine registration workflow.
- Adds optional LightGlue matching with ALIKED learned features as the second stage.
- Adds optional PyCOLMAP two-view geometric verification as the final stage for candidate correspondences.
- Uses a shared independent homography validator for every stage; no matcher bypasses the existing inlier, reprojection-error, feature-coverage or feature-spread gates.
- Records the chosen feature engine and attempted fallback chain per raw image.
- Verifies the registration target CRS against the orthomosaic CRS before any registration result can be used for map coordinates.
- Relative PyCOLMAP geometry is not treated as geographic positioning. Only a validated direct transform into the georeferenced orthomosaic is eligible for geographic output; unregistered detections remain in image-pixel coordinates.

## Optional installation
- Added `Install_Advanced_Localization_Components.bat` for installing PyTorch (only if absent), PyCOLMAP and upstream LightGlue into the app's existing private virtual environment.
- Base inference does not require these optional libraries. If they are absent or fail, the application continues with the earlier matcher stages.

## Verification boundary
- Static compilation and focused synthetic tests are recorded in `VALIDATION_v2.1.10.10.md`.
- Actual LightGlue/ALIKED and PyCOLMAP package execution is not claimed in this build environment because those optional libraries are unavailable here.
- No Windows/CUDA installation acceptance, real-flight registration accuracy benchmark, control-point residual analysis or survey-grade positional claim is made.
