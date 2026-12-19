# Solar PV Thermography Detection App v2.1.9.7

## Whole-box boundary rule
- An OBB is rejected in Annotation, Label Inspector, dataset preparation and training cleanup if any of its four corners lies outside the source image.
- No clipped fragment or replacement partial box is created.
- Existing OOB label rows are backed up and removed; an image whose OOB rows were its only annotations is backed up and removed from the active labelled dataset.
- Ordinary source datasets contribute only images with non-empty valid OBB labels. Missing/empty-label images are excluded; only explicitly registered Negative Samples may enter as background.
- Annotation export and Make Dataset no longer export reviewed/empty tiles as automatic negatives.

## Annotation UI enforcement
- Drag-based and four-point OBB drawing rejects the complete annotation when any source-image corner is outside bounds; it does not clamp or fit a partial box.
- Restored sessions/autosaves drop OOB boxes before they can be saved again.

## Inference efficiency
- Orthomosaic inference uses bounded overlapping tile batches with one cached model, preserves tile-to-parent coordinate translation, rejects padded-edge-dependent detections and merges cross-tile duplicates.
- Raw images remain full-frame and untiled. CPU loading is pipelined with the previous GPU batch; GPU batch size remains bounded and automatically reduces after CUDA OOM.
- Added a dedicated orthomosaic tile batch size (default 8), separate from raw batch and worker settings.
- Raw loader prefetch overlaps decoding of the next bounded batch with current GPU inference; only current plus one next batch are held in memory.

## Input/output security
- Raw folder discovery does not follow symlinked directories/files and verifies each resolved file is inside the selected folder.
- Anomaly output must be the sibling `images detected with anomaly` directory; symlinked output paths/manifest entries are rejected. Only app-manifest-listed regular files are eligible for cleanup, and untracked output files are never overwritten.

## Validation boundary
- No tests were written, edited or run.
- Runtime modules are syntax-compiled only. Windows GUI, CUDA, 500-image throughput and real-world detection accuracy still require verification on the target workstation.

## ONNX export workflow
- Added a visible Export trained model to ONNX panel under Model training.
- Added a validated `/api/v1/model/export-onnx` API endpoint.
- Exports FP32 ONNX from a trained `.pt` checkpoint using the checkpoint-recorded input size when available.
- Uses a temporary staged checkpoint inside the chosen output folder so Ultralytics cannot overwrite the original `.pt` or an adjacent model file.
- Refuses to overwrite existing `.onnx` or metadata files.
- Writes a `.onnx.metadata.json` sidecar with canonical 41-class map, checkpoint and ONNX SHA-256, opset, dynamic/static setting, variant and input size.
- Serializes ONNX export with active inference and refuses export while training is active.
- ONNX inference is NOT integrated into Detect & Review in this release; it remains `.pt` only.


## Follow-up audit corrections
- Annotation corner-resize now preserves the pointer's true coordinates. If any resized OBB corner leaves the image, the shared save-time validator discards the complete OBB; it no longer clamps a partial issue to the image edge. Whole-box move remains constrained inside the image.
- Orthomosaic inference now rejects a predicted OBB as a whole if any of its four corners extends into artificial padding or outside the tile's valid source pixels. It no longer clips a prediction into a partial polygon. Overlapping tiles can still provide a complete detection.
- ONNX export is serialized against the same lock as inference, refuses active inference/export conflicts, uses exclusive output creation, and cleans up partially created files after an export failure. Existing model and metadata files are never overwritten.
- The ONNX export panel is nested inside the Training subtab and is hidden while Metrics or Negative Samples is selected.
- ONNX release metadata reports the checkpoint-derived input size.
