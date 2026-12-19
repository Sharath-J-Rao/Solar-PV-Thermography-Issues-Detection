# Solar PV Thermography AI v2.1.9

## Training and background-sample improvements

### Shared Negative Samples subtab
- Adds a persistent shared pool of background-only image folders under `Files/negative_samples/negative_samples.json`.
- Categories include Ground, Sky, Vegetation, Reflections / glare, Tracker / mounting structures, Normal PV / non-defect surfaces, and Other background.
- Registered image folders are included automatically in every new training preparation.
- Original negative images remain in their original folders. The preparation step copies them into the temporary virtual dataset and writes matching empty YOLO-OBB label files so they are treated as true background images with no defect boxes.
- Duplicate paths, duplicate negative-image content, and identical files already present in positive datasets are skipped. Hashing is streamed in 1 MB chunks and is only performed when the shared negative pool is non-empty. Do not add images containing a labelled defect.

### Live metrics and run console
- The Metrics subtab now renders an epoch-by-epoch table from the active run's `results.csv`.
- The table refreshes while training is running. The charts continue to use all recorded rows.
- The Run Console is limited to a start message and an end message containing final mAP50-95, mAP50, precision and recall where recorded. Errors are shown as the end message.

### Automatic temporary dataset-cache cleanup
- Adds an enabled-by-default Settings → Folder Paths option.
- After a training run succeeds or fails, only that run's generated `virtual_merge_*` folder is removed.
- Original datasets, registered negative-sample source images, training runs, checkpoints, model weights and model-YAML cache are not removed.

### Retained startup fixes
- No folder picker at startup. The launcher uses the Global Settings saved path, falling back to the configured `D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files` directory only when no valid saved path exists.
- Relative/corrupt values such as `ECHO is off` are rejected by the shared path resolver.
- The launcher and training installer use the same resolved Files/venv location.
- The training-components installer no longer expands the path inside a parenthesized CMD block.

## Important workflow
1. Start v2.1.9. There is no startup folder picker.
2. Open Train → Negative Samples and add background-only folders once. The pool persists across restarts and future training runs.
3. Open Train → Training, select the positive dataset parent folder, then Scan & prepare. The summary includes the shared negative images.
4. Start training. The Metrics tab updates as each epoch is recorded.
5. The Run Console reports start and final outcome/metrics. The temporary virtual dataset cache is removed automatically when the setting is enabled.

## Validation statement
No tests were written, modified, or executed for this release, as requested. The package has not been run on the user's Windows RTX 4090 machine in this session. Windows-side training dependency installation and an actual GPU training run still require confirmation on that machine.
