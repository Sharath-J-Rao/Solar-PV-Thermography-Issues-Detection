# Solar PV Thermography Detection App

Current package line: **2.1.10.69.4**.

This repository contains the source for the Solar PV thermography detection application, its browser interface, inference/training workers, deployment utilities and supporting documentation.

## Install and launch

1. Extract the source archive or clone this repository.
2. On Windows, run `Launch_Solar_PV_Thermography_Detection_App.bat`.
3. Install optional training components with `Install_Training_Components.bat`.
4. Install optional advanced localization components with `Install_Advanced_Localization_Components.bat`.
5. Install ONNX DirectML/CUDA components only for the corresponding machine and runtime.

The launcher creates and uses the application's permanent virtual environment and data folders. Model weights and project data are not committed to this repository.

## Current documentation

- [Changelog](CHANGELOG.md) — concise summary of the current release line.
- [Current status](STATUS.md) — current implementation and validation boundaries.
- [Hosted deployment](HOSTED_DEPLOYMENT.md) — hosted-mode configuration and security requirements.
- [Training quickstart](TRAINING_QUICKSTART.md) — preparing and starting training.
- [Training diagnostics](TRAINING_PERFORMANCE_DIAGNOSTICS.md) — performance guidance.
- [Documentation index](docs/README.md) — active technical guides and archived records.
- [Current implementation log](docs/IMPLEMENTATION_LOG_v2.1.10.69.4.md).
- [Current validation record](docs/VALIDATION_v2.1.10.69.4.md).

## Scope boundaries

The current inference contract remains the canonical 41-class thermal taxonomy and three-channel model input. RGB/reflectance multi-band support is not advertised as production-ready. ONNX CUDA and DirectML are optional; TensorRT is not installed by the dependency installers.

Historical audits and per-increment progress files are retained under `docs/history/` for traceability. They are not authoritative over the current source or current documentation.
