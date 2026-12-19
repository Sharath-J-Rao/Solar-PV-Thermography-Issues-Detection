# Release notes — v2.1.10.19

## Highlights

- Complete image-detection ZIP with byte-identical original images, separate OBB-annotated copies, EXIF/GPS/ICC/XMP preservation checks, metadata inventories and image-pixel annotation sidecars.
- Stable raw-frame detection identity is retained through registration and map deduplication.
- Detection persistence uses non-destructive reconciliation and protects prior records for failed assets.
- Make Dataset reuses inference raster conversion, stages outputs transactionally and validates 41-class OBB dataset structure before promotion.
- Reviewed Missed Issues can be opted into Scan & Prepare as training-only supplemental datasets, reusing the existing annotation exporter and dataset builder.
- Legacy training requests that referenced expired `virtual_merge_.../data.yaml` paths are normalized to the original dataset parent and rebuilt in a fresh run-owned cache.
- Cache cleanup protects paths referenced by other queued/running/cancelling/interrupted job records and fails closed if references cannot be inspected.

## Preserved

The v2.1.10.2+ feature baseline remains protected: 41-class YOLO26-OBB, N/S/M/L/X models, seven optimizer choices, both OBB heads and folder supervision, negative-sample tooling, three inference modes, raw-image-primary Option 2, Make Dataset mapping, localization fallback, and module-dimension capture.

## Validation

Static checks only: 35 Python source files parsed; 5 JSON files parsed; embedded UI JavaScript syntax passed; all 18 existing test files are unchanged. No tests were run, modified, added or removed.

## Known limitations

Windows/GPU runtime, Run_5.1 checkpoint presence on the user's drive, real camera metadata round-trip, actual Make Dataset generation, full review-to-training GUI acceptance, sensor radiometry, field localization, `.pt`/ONNX parity and site-level model accuracy remain unverified. See the engineering audit and validation report.
