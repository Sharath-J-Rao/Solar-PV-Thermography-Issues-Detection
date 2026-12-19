# v2.1.10.18 — image detection ZIP download and EXIF preservation

## User-visible change

After an inference run that includes raw images and produces image detections, Detect & Review now shows an **Images ZIP** button. It downloads the source photographs and the corresponding image-pixel OBB annotations.

## Archive naming

- Option 2 (orthomosaic + raw-image folder): `<orthomosaic-name>.zip`.
- Standalone raw-image batch: `<images-folder-name>.zip`.

The ZIP is stored internally with a job-unique name so separate inference runs do not overwrite each other.

## Archive contents

- Only original images with detections, retaining relative subfolder paths.
- Original image-pixel OBB JSON sidecar for each image.
- Combined `detections.json` and `detections.csv`.
- `manifest.json` with image hashes, registration context, omissions and metadata-preservation policy.
- Same-basename XMP sidecars when present.

## EXIF/GPS preservation

Original images are copied byte-for-byte. No image is decoded, drawn on, resized or re-encoded. Embedded EXIF, GPS, TIFF, ICC and vendor metadata therefore remain intact. Archived image and XMP member SHA-256 hashes are checked before the ZIP is made available.

The ZIP does not burn OBB lines into the evidence images; annotations remain in the sidecar files so source pixels and camera metadata remain unchanged.

## Carried forward

The `.17` Make Dataset raster conversion, palette, staged-build and overlap safeguards remain included. All existing 41-class, YOLO26-OBB, N/S/M/L/X, seven-optimizer, folder supervision, module-dimensions, `.pt`/ONNX and Option 2 behavior is retained.

## Verification boundary

No tests were run, changed, added or removed. See `VALIDATION_v2.1.10.18.md` for static checks and target-environment qualifications.
