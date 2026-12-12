# SolarPV status — v2.1.10.48

This package includes the requested Windows installer path repair and automatic dependency installation flow. It is a local training build, not a hosted-production certification.

## Install flow

- Run `Launch_Solar_PV_Thermography_Detection_App.bat`: it creates/reuses the private environment, installs the base runtime extras, runs the deployment preflight, and logs dependency installation.
- Run `Install_Training_Components.bat` when ready to train: it chooses one PyTorch wheel (CUDA for a detected supported NVIDIA driver, CPU otherwise), then installs the pinned ONNX and Ultralytics requirements into the same private environment and verifies imports/versions.
- Preferred permanent data/environment folder: `D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files`. If unavailable, the installer uses a sibling `SolarPV_Thermography_AI` folder beside the extracted ZIP folder. Application files are not written inside the extracted source folder.
- All five component installers use the same folder resolver. Missing/invalid saved paths are rejected. The app data and private-environment layout is retained.

## Validation carried forward

The source baseline in .47 passed 312 tests with 6 platform skips. Per the current request, no tests or dependency installation were run for .48. The .48 GPU/CPU choice and path flow therefore need confirmation by running the packaged installers on the target computer.

## Existing release limitations

Training worker extraction remains partial; real-site accuracy, CUDA throughput, and hosted production acceptance are outstanding. Model input is three-channel uint8. See `RELEASE_NOTES_v2.1.10.48.md` and `VALIDATION_v2.1.10.48.md`.
