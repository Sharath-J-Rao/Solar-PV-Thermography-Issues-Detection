# Engineering audit — v2.1.10.18

## Finding resolved

The per-image detection ZIP writer, export registration and API download route were already present in the `.17` source, but Detect & Review did not expose a user-facing action to download the ZIP. This made the completed archive inaccessible from the normal GUI workflow. `.18` adds the missing UI handoff.

## Metadata preservation

- Original images are archived without image decoding or re-encoding.
- ZIP image members are stored without ZIP compression to avoid unnecessary processing and make byte identity straightforward.
- Embedded EXIF/GPS, TIFF tags, ICC profiles and vendor-specific metadata are preserved because the image file bytes are copied unchanged.
- Matching same-basename XMP sidecars are included unchanged where present.
- SHA-256 is checked for each archived image and XMP sidecar, and the ZIP CRC is checked before the archive is atomically published.

## Output contract

- Option 2: download filename derives from the source orthomosaic name.
- Standalone raw-image batch: download filename derives from the selected raw-image folder name.
- Only source images with one or more detections are included.
- Source-relative subfolder structure is retained under `<archive-root>/images/`.
- Per-image JSON annotations use original full-frame pixel coordinates (top-left origin). Combined `detections.json`, `detections.csv`, `manifest.json` and `README.txt` are included.
- Original inputs and inference results are not modified by export.

## Boundaries / remaining qualifications

- External `.xmp` sidecars are included when they share the image basename. Unrelated files and other vendor sidecar naming conventions are not automatically bundled.
- The ZIP contains the original images and annotation sidecars; it does not paint OBB graphics into the original image pixels. This is intentional to avoid changing the evidence image or its metadata.
- Embedded metadata preservation is byte-level, not a claim that every camera vendor uses standard EXIF tags. Vendor-specific metadata remains intact in the original bytes; interpretation remains the responsibility of a compatible metadata reader.
- The archive is built at inference completion, so its initial annotation/review status reflects the completed inference result. Later browser-only unsaved edits are not silently written back into this immutable export.
- The feature applies to inference modes that include raw source images. Orthomosaic-only inference has no source photographs to package.
- No tests were run, edited, added or removed. Windows-browser download behavior and real camera file metadata should be accepted in the target environment.
