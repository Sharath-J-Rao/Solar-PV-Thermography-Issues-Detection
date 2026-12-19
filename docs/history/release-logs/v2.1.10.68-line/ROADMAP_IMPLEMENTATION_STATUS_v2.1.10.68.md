# Roadmap implementation status — v2.1.10.68

## Dataset and inference items completed in this increment

- Poly / Thin-film source-folder holdout is stratified independently by technology, with class-coverage protection and per-technology reporting.
- Single and batch Make Dataset generate a separate `gray scale/<technology>/<dataset>_gray` mirror.
- Grayscale mirrors apply `_gray` to dataset, image, label and relevant sidecar stems; YAML/list/export-manifest paths are rewritten.
- Already-grayscale content is copied without pixel re-encoding; colour and palette imagery are converted to luminance.
- Existing unchanged grayscale mirrors are skipped; changed/incomplete mirrors are repaired transactionally.
- Batch size default and built-in presets are 8; model loader continues to use the standard three-channel image input.
- Make Dataset retains the four configured tile-spanning issue classes at internal seams and preserves PNG output.
- Per-source parent-defect IDs are recorded in the manifest for every tile fragment.
- Inference reconstructs one logical OBB for compatible adjacent cross-tile fragments for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation. Exports retain the logical ID and tile provenance.

## Remaining main deliverables

1. MCP Co-Pilot: end-to-end orchestration/mutation acceptance, authenticated identity, RBAC/tenant isolation and external-host interoperability.
2. AI-controlled training: experiment lifecycle/scheduling, historical performance analysis, comparison and validated candidate selection against expert protocols and labelled site data.
3. API modularization: remaining route/schema/service/dependency/configuration/database/executor extraction and API-free dependency injection.
4. Independent workers: fully independent API/inference/training process acceptance, Windows/CUDA lifecycle, crash/restart and recovery validation.

## External acceptance still needed

- RTX 4090 benchmark and training accuracy comparison.
- Labelled solar-site validation of the logical defect stitching thresholds and unseen-site generalization.
- Windows/CUDA and installer acceptance.
- Full project test suite and production-size raster acceptance.
