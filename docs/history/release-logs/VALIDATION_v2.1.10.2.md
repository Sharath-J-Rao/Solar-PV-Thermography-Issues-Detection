# v2.1.10.2 validation record

- Python compilation passed for `thermoai/negative_samples.py`, `thermoai/api.py`, `thermoai/ui.py`, `thermoai/dataset_builder.py`, and `run_api.py`.
- Embedded browser UI JavaScript passed `node --check`.
- Synthetic ordinary-image scenario passed: a selected 90×70 region was saved as one standalone lossless PNG crop; source image bytes were unchanged.
- Synthetic georeferenced GeoTIFF scenario passed: a three-band `uint16` EPSG:32642 orthomosaic region was read through raster windows and automatically split into nine 1024×1024 GeoTIFF samples with 10% overlap. Each output retained all three bands, the source data type, CRS and per-window affine transform. The original orthomosaic bytes were unchanged.
- The generated image paths were returned by the shared Negative Samples registry and were discoverable by the explicit-negative training collector.
- Negative Samples crop API defaults are 1024×1024. The unrelated Make Dataset and inference tile defaults were not changed by this increment.
- Package metadata, runtime version strings, launcher and training installer are synchronized to `2.1.10.2`.
- ZIP integrity was checked after packaging.

Not tested: Windows browser GUI interaction, actual customer orthomosaics, proprietary radiometric JPEG workflows, the complete automated test suite, or CUDA training. Existing test files were not modified or executed.
