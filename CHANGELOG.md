## V2.9.63 — Live Global Settings Inheritance Across Annotate, Make Dataset, Train & Detect

- **Reactive Settings Store & Blank-Input Pre-Filling (`thermoai/web/index.html`, `thermoai/api.py`):** Wired `PATHS` (`TrainingInputFolder`, `TestingDataFolder`, `DetectInputFolder`, `ExportDatasetFolder`, `WeightsFolder`), `GENERAL` (`TileProfile`, `TileOverlapPct`), `DETECTION` (`Conf`, `NMS_IOU`), and `UI` (`Theme`, `AccentColor`) through `useServerSettings()` and `inferDefaultBrowseFolder()` so blank workspace fields and `Browse…` dialogs across **Annotate**, **Make Dataset**, **Train**, and **Detect** automatically inherit saved Settings defaults, and `GET /api/v1/models` discovers `.pt`/`.onnx` files inside `PATHS.WeightsFolder`.

