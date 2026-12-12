# SolarPV v2.1.10.48 — Windows setup and training dependency selection

- Fixed the CMD subroutine failure for paths containing parentheses by creating app directories in PowerShell.
- Preferred application/data path is `D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files`; if it is missing, setup selects a sibling `SolarPV_Thermography_AI` folder beside the extracted ZIP folder.
- The shared resolver rejects malformed or missing saved folders. All five optional installers use the same resolver and validate the selected folder.
- The launcher installs base runtime dependencies automatically. The separate training installer selects a single PyTorch build based on a supported NVIDIA driver, installs pinned ONNX/Ultralytics requirements, and checks imports/versions.
- PyTorch is pinned to 2.9.1 and Ultralytics to 8.4.231 to retain the tested model/runtime contract. The official PyTorch wheel channels are used for CPU/CUDA selection.

No dependency install or tests were run in this environment, as requested. The .47 baseline had 312 passing and 6 skipped tests. Run the installers on the target Windows machine to validate its actual folder availability, network access, NVIDIA driver, and package installation.
