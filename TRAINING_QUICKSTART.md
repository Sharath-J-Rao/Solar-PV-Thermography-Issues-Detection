# Start model training

1. Extract the ZIP to a permanent folder.
2. Run `Launch_Solar_PV_Thermography_Detection_App.bat`. It creates or reuses the private Python environment and automatically installs the base application requirements.
3. After the app has started once, close it and run `Install_Training_Components.bat`. It selects one PyTorch build automatically: NVIDIA CUDA when a supported NVIDIA driver is available; CPU otherwise. It then installs ONNX and the pinned Ultralytics version and verifies the installed packages.
4. Restart the app, open **Training**, select a valid dataset, set training options, and click **Start training**. On CUDA, **Auto-tune data workers** is enabled by default; it respects the CPU resources assigned to the process and caps at four workers on Windows. Disable it only when you need to use the exact manual Workers value.

Preferred permanent application/data folder: `D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files`. If that folder is unavailable, setup creates `SolarPV_Thermography_AI` beside the extracted ZIP folder, not inside the source folder. All install logs are written under the app folder's `logs` directory.

The optional ONNX CUDA/DirectML installers configure inference providers separately from PyTorch training. Multispectral model input is not supported; current model input is three-channel uint8.

For slow CUDA training, first review [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md). v2.1.10.61 throttles dashboard telemetry and avoids a synchronous metrics flush on every batch.


## CUDA throughput and deterministic mode

For new settings files, **Deterministic** now defaults to Off. PyTorch's deterministic algorithms can be slower than nondeterministic alternatives; use this setting when reproducibility is more important than single-run throughput. AMP and deterministic mode are separate settings: enabling AMP does not disable deterministic algorithms.

Existing settings are preserved. If this installation already has **Deterministic** checked, turn it off manually under Training Parameters to use the throughput-oriented mode for a new run. The app does not silently rewrite saved preferences.

A resumed Ultralytics checkpoint restores its saved training arguments. With the pinned Ultralytics 8.4.231 trainer, `deterministic` is not among the resume-time override fields. If the checkpoint was created with deterministic mode enabled, changing the UI setting will not change that resumed run; start a new run from the saved `last.pt`/`best.pt` weights instead of using **Resume from last** to apply the faster setting. This starts a new optimizer/scheduler run rather than continuing the previous optimizer state.


## RAM-aware prefetch

The custom folder-supervision OBB training loader bounds queued batches based on estimated available RAM. Linux cgroup limits and native Windows/POSIX memory probes are used without requiring psutil. The setting does not change labels, augmentation or model math. See `TRAINING_PERFORMANCE_DIAGNOSTICS.md` for limitations and RTX 4090 measurement steps.
