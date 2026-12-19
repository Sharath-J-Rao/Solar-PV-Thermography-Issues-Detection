# Solar PV Thermography Detection App v2.1.10.5

## Included
- Preserves v2.1.10.2 inference, training and Negative Samples features.
- Adds the production-persistence work from the current integration branch: versioned SQLite schema, 41-class detections, reviewer notes/status history, persistent jobs/runs, dataset/model records and export records.
- Removes severity from the active workflow.
- Fixes the Option 2 raw-image count variable that could raise a `NameError` after image inference/registration had completed.

## Important limitations
This is a staged production-integration build, not a claim that all Builder Pack work packages are complete. In particular, the reviewed-missed-issue action is not yet connected to the Detect & Review UI, its sample exporter still needs consolidation with the existing annotation exporter, training is not process-isolated, ONNX Runtime is not the active detection backend, LightGlue/PyCOLMAP are not integrated, and no external company-platform connector is included.
