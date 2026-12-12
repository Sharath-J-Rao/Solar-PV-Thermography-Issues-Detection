# Start model training

1. Extract the ZIP to a permanent folder.
2. Run `Launch_Solar_PV_Thermography_Detection_App.bat`. It creates or reuses the private Python environment and automatically installs the base application requirements.
3. After the app has started once, close it and run `Install_Training_Components.bat`. It selects one PyTorch build automatically: NVIDIA CUDA when a supported NVIDIA driver is available; CPU otherwise. It then installs ONNX and the pinned Ultralytics version and verifies the installed packages.
4. Restart the app, open **Training**, select a valid dataset, set training options, and click **Start training**. On CUDA, **Auto-tune data workers** is enabled by default; disable it only when you need to use the exact manual Workers value.

Preferred permanent application/data folder: `D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files`. If that folder is unavailable, setup creates `SolarPV_Thermography_AI` beside the extracted ZIP folder, not inside the source folder. All install logs are written under the app folder's `logs` directory.

The optional ONNX CUDA/DirectML installers configure inference providers separately from PyTorch training. Multispectral model input is not supported; current model input is three-channel uint8.

For slow CUDA training, first review [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md). v2.1.10.61 throttles dashboard telemetry and avoids a synchronous metrics flush on every batch.
