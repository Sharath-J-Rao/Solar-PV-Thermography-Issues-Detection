# v2.1.10.2 — Negative Samples region clipping

## User-facing changes

- Added a crop editor inside Train → Negative Samples. It accepts any supported image, including a mixed image containing both defects and clean areas.
- The user loads a preview and draws a rectangular crop around a clean/background-only area. Only that selection is written as a new image; the original file and its labels/annotations are untouched.
- Georeferenced TIFF/GeoTIFF sources are detected from raster CRS metadata and automatically tiled. The default tile profile is 1024×1024 with 10% overlap to match the app's square training profile; tile width, height and overlap remain configurable.
- Raster crops are read using raster windows and saved as standalone GeoTIFFs. Source pixel values, band count, CRS and per-tile affine transform are retained. Large source orthomosaics are not loaded fully into memory for preview or cropping.
- Ordinary images save as lossless PNG crops. The user can optionally tile a large non-georeferenced image.
- Crop outputs are stored under the app's permanent `negative_samples/clipped/<category>` directory and registered automatically in the shared pool.
- Registered crops follow the existing explicit-negative training path: empty OBB labels are created in the temporary virtual dataset and all 41 classes become active negatives.
- The existing complete-background-folder registration remains available as a separate optional action.

## API additions

- `POST /api/v1/train/negative-samples/preview` creates a bounded-size preview and reports original image dimensions and orthomosaic detection.
- `POST /api/v1/train/negative-samples/clip` saves a selected pixel window as one crop or a set of tiles and registers the output directory.

## Important usage note

Only select regions that are genuinely free of all target classes. A clipped region is treated as verified background for the entire 41-class taxonomy. Do not include even a small defect instance in the selected rectangle.
