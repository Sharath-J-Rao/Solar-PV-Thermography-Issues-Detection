# Implementation log — Solar PV Thermography Detection App v2.1.10.25

## Rebuilt integration from the last verifiable archive

The last retrievable complete archive was v2.1.10.20. The v2.1.10.21–v2.1.10.24 packages referred to in earlier chat messages were not present in the saved files, so this release rebuilds their claimed source changes from the v2.1.10.20 tree and the available unfinished v2.1.10.21 working patch.

## Implemented in this combined rebuild

1. **Persistent detection reclassification and OBB editing**
   - Canonical 41-class lookup at the API boundary.
   - Four-corner geometry validated in original source-image pixels.
   - SQLite detection row, inference result payload and source-image evidence updated in one transaction.
   - Old/new geometry and class saved as append-only review events.
   - Undo restores the last class/geometry change.

2. **False-positive exclusion and undo**
   - Added a soft `excluded_at` state through forward-only SQLite migration v8.
   - Excluded detections remain in the database and review history.
   - Normal detection lists, GeoJSON and reviewed image ZIPs omit excluded detections.
   - Show excluded toggle allows audit access; undo restores the previous state.
   - No YOLO-specific “Dismiss” action was introduced.

3. **Fresh annotated image ZIP after review**
   - Inference results retain compact full-frame source-image evidence and source-root provenance.
   - Review, class/OBB edit, exclusion and undo can regenerate the image ZIP from persisted current state.
   - ZIP revisions are immutable and uniquely named; the latest reviewed revision becomes the job download.
   - If regeneration fails, the UI hides the stale ZIP instead of presenting it as current.

4. **JPEG annotations for TIFF and ordinary image sources**
   - Every annotated copy is a JPEG; originals remain byte-for-byte in the archive.
   - Transferable EXIF, nested EXIF, GPS, ICC and XMP metadata are embedded and compared.
   - TIFF storage offsets that necessarily change across TIFF-to-JPEG conversion are excluded from numeric equality checks and remain recorded in the original-source metadata inventory.

5. **Global Settings shortcut**
   - Persistent titlebar gear shortcut opens Global Settings.
   - Existing Settings tab remains available.

6. **Independent testing data path**
   - Added a separate persistent Testing data (independent held-out set) folder selector under Global Settings.
   - The path is separate from Training input and is not mixed into training or validation.
   - Independent model evaluation and stored evaluation metrics are not claimed complete in this rebuild.

7. **Physical module dimensions in metres**
   - Default width 2.3 m and height 1.1 m.
   - New API payload uses `width_m` and `height_m`.
   - Legacy `length_mm` and `height_mm` inputs are normalized to metres.
   - UI and export metadata use metres.

## Migration and compatibility

- SQLite schema advanced from v7 to v8; migration adds `detections.excluded_at` and an index without deleting existing records.
- Existing `.pt` and ONNX inference paths, 41-class taxonomy, training controls, Option 2 raw-image-primary workflow, review statuses and existing launchers/installers remain in the source tree.
- No AI Assistant, provider connection, AI-controlled training/inference tools or MCP gateway were implemented. Those remain last.

## Not claimed complete

- Independent test-set model evaluation, metrics database/UI, and model generalization results.
- Automatic module-to-image geometric association; dimensions remain reference metadata, not a pixel-scale calibration.
- Complete recovery/acceptance on clean Windows systems, CUDA/DirectML provider parity, MuSGD target-runtime qualification, vendor radiometry, field accuracy and performance qualification.
- GitHub synchronization of this rebuild.
- Full pytest suite and test-file changes; tests were not modified or executed.
