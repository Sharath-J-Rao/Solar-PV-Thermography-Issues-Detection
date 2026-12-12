# Solar PV Thermography Detection App v2.1.10.61

**Stabilized source release.** The Windows setup flow installs base application requirements automatically.

## Install and start training

1. Extract this ZIP.
2. Run `Launch_Solar_PV_Thermography_Detection_App.bat`; it creates/reuses the private environment at `<application-folder>\venv`, installs base requirements, and runs deployment preflight. Pip downloads/build wheels are cached in `<application-folder>\cache\pip`, both under the permanent application folder.
3. To train, run `Install_Training_Components.bat`. It selects CUDA PyTorch for a supported NVIDIA driver or CPU PyTorch otherwise, then installs ONNX and pinned Ultralytics into the same environment.
4. To enable MCP, run `Install_MCP_Components.bat`; it installs the MCP SDK into that same persistent private environment. Restart the external MCP host after copying its configuration from the AI Co-Pilot tab.
5. Restart the app and follow [TRAINING_QUICKSTART.md](TRAINING_QUICKSTART.md).

## AI Co-Pilot, training controls, and MCP

The AI Co-Pilot can inspect jobs/settings/detections and propose supported actions for explicit operator approval. Training can be paused/resumed cooperatively at a safe batch boundary; cancellation remains available. Chat transcripts are stored in SQLite by browser-local conversation ID with bounded retention. Uploaded image bytes are not persisted as chat transcript content.

MCP tools run through a separate stdio process managed by an external MCP host. The MCP SDK is installed into the same private venv as the app. See [docs/AI_TRAINING_ADVISOR.md](docs/AI_TRAINING_ADVISOR.md) and [docs/MCP_COPILOT.md](docs/MCP_COPILOT.md).

## Training Metrics

The Metrics tab reconnects to active jobs independently of the page-level monitor. Current batch progress, loss values, and learning rate are read from a throttled atomic live snapshot (at most every 1.5 seconds plus epoch end); epoch history continues to be read from `results.csv`.

## Release status

This release removes per-batch host synchronization from live metrics and enables conservative CUDA DataLoader worker auto-tuning. RTX 4090 hardware validation, external MCP handshake, Windows installer execution, and production acceptance remain open. See [STATUS.md](STATUS.md), [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md), [RELEASE_NOTES_v2.1.10.61.md](RELEASE_NOTES_v2.1.10.61.md), [IMPLEMENTATION_GAPS_v2.1.10.61.md](IMPLEMENTATION_GAPS_v2.1.10.61.md), [ROADMAP_IMPLEMENTATION_STATUS_v2.1.10.61.md](ROADMAP_IMPLEMENTATION_STATUS_v2.1.10.61.md), and [VALIDATION_v2.1.10.61.md](VALIDATION_v2.1.10.61.md).
