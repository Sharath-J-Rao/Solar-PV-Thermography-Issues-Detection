# Start model training

1. Extract the ZIP to a permanent folder.
2. Run `Launch_Solar_PV_Thermography_Detection_App.bat`. It creates or reuses the private Python environment and automatically installs the base application requirements.
3. After the app has started once, close it and run `Install_Training_Components.bat`. It selects one PyTorch build automatically: NVIDIA CUDA when a supported NVIDIA driver is available; CPU otherwise. It then installs ONNX and the pinned Ultralytics version and verifies the installed packages.
4. Restart the app, open **Training**, select a valid dataset, set training options, and click **Start training**. On CUDA, **Auto-tune data workers** is enabled by default; disable it only when you need to use the exact manual Workers value.

Preferred permanent application/data folder: `D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files`. If that folder is unavailable, setup creates `SolarPV_Thermography_AI` beside the extracted ZIP folder, not inside the source folder. All install logs are written under the app folder's `logs` directory.

The optional ONNX CUDA/DirectML installers configure inference providers separately from PyTorch training. Multispectral model input is not supported; current model input is three-channel uint8.

For slow CUDA training, first review [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md). v2.1.10.61 throttles dashboard telemetry and avoids a synchronous metrics flush on every batch.


## Grayscale and palette-indexed images

Training accepts ordinary RGB, grayscale (1/L/LA/I) and palette-indexed (P) image files. The training data loader reads these as three-channel BGR for the YOLO model; do not change the model input channel count to one. Train → Scan & prepare reports the detected source image modes in its preparation summary/manifest. The default batch size is **8** for both the base setting and the built-in CPU/GPU presets. Hue and saturation augmentation default to zero, with mild value augmentation (0.2), because colour shifts can alter a thermal palette; only enable stronger HSV augmentation for a colour dataset after validation.

Make Dataset creates two independent outputs for each newly generated dataset:

- Original: `Datasets/<technology>/<dataset>`
- Grayscale mirror: `Datasets/gray scale/<technology>/<dataset>_gray`

Already-grayscale files are copied byte-for-byte into the mirror. Colour and colour-palette images are converted to 8-bit luminance; labels, image lists, YAML roots and georeferencing sidecars are renamed/repointed consistently. Select the `gray scale` folder explicitly in Train to train only on the grayscale mirror. A normal scan of the parent `Datasets` folder excludes `gray scale` so original and mirrored images are not silently duplicated in one run.

## One source defect across multiple dataset tiles

Make Dataset retains `parent_defect_id` and per-tile fragment geometry in `export_manifest.json` under `logical_defect_groups`. This keeps the source feature traceable when its visible geometry is clipped into separate tile labels. The YOLO-OBB `.txt` schema remains unchanged: standard YOLO does not learn identity across different image files from metadata IDs.

During orthomosaic inference, the postprocessor consolidates compatible adjacent same-class tile fragments for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation. The result includes `logical_defect_id`, `stitched_fragment_count` and contributing tile IDs in exported GeoJSON properties. The geometry/orientation thresholds are conservative heuristics; verify them against the physical table/string layout before treating every grouped feature as one confirmed electrical defect.
