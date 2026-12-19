# Solar PV Thermography Detection App v2.1.9.3

## Automatic out-of-image OBB label cleanup

- Existing datasets are migrated automatically when opened in Label Inspector or scanned for training.
- YOLO-OBB rows are removed if any of their four normalized corners is non-finite or outside the inclusive image bounds [0, 1]. Boxes that touch the edge but remain inside are retained.
- Original label files are backed up under `_label_backups/<timestamp>/labels/`.
- If every annotation in a previously labelled image is removed by this boundary cleanup, the image, label and georeferencing sidecars are removed from the active dataset; recoverable copies are stored under `_label_backups`. It is not converted into a negative sample.
- Training image-list files are updated when images are removed, preventing stale references on later runs.
- Make Dataset no longer clips defect polygons/OBBs at tile edges to create partial labels; it keeps the object only in tiles containing the complete OBB.
- The Training scan summary reports removed rows, modified label files and removed images.

No test files were changed and no tests were run.
