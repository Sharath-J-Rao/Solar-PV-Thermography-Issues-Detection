# Implementation log — v2.1.10.7

## Protected baseline
- Built from v2.1.10.6. Preserves all v2.1.10.2 capabilities and the v2.1.10.6 reviewed-missed-issue integration.
- 41-class taxonomy remains authoritative (indices 0–40).
- No severity feature was reintroduced.
- Existing training engine, YOLO26 OBB folder-supervision trainer, model variants, optimizer choices and virtual-split strategies remain the same.

## Workstream B — isolated training worker
- Added `run_training_worker.py` as a child-process entry point. It invokes the existing `start_training` handler and existing `YOLO26OBBAdapter`; no second training algorithm or trainer was introduced.
- The API creates the training run and job atomically in SQLite before launching the child.
- Added an atomic training-slot reservation so a second API instance cannot create a concurrent training job while one is queued/running.
- The API persists child PID, worker log, context path and cancellation path in the existing job progress record.
- The job recovery routine keeps a live isolated training child running across an API restart; abandoned/dead processes are marked interrupted rather than being incorrectly reported as active.
- Added `POST /api/v1/jobs/{job_id}/cancel`. Cancellation is cooperative: Ultralytics callbacks observe a persisted cancellation signal at pre-training setup, batch-end and epoch-end boundaries. The process is not forcibly killed mid-batch.
- A cancelled run retains its run folder, log and partial metrics where available, but does not register/promote its partial checkpoint as a released model.
- Added one Cancel Training UI action, linked to the existing training job ID and live-metrics flow.
- Cancellation signal/context files are cleaned up after the supervised child exits.

## Verification performed
- Python compilation: passed for application modules and worker entry point.
- UI embedded JavaScript: extracted and `node --check` passed.
- SQLite job reservation/recovery smoke: passed (live worker retained, concurrent run rejected, dead worker marked interrupted, foreign-key check clean).
- Worker API handoff smoke: passed using an intentionally invalid dataset path; child process started, validated the request, persisted a failed job and worker log. This validates process handoff/error persistence, not successful model training.
- Cancellation endpoint smoke: passed; cancellation flag and job phase persisted.
- Cancellation callback wiring smoke: passed with a mocked Ultralytics model; actual GPU training/cancellation was not run.
- Existing tests were not modified or run, per instruction.
- Windows GUI and actual CUDA/GPU training were not available for validation in this environment.

## Still outstanding (do not treat as complete)
- Inference jobs still use in-process/background-thread execution; they are persisted, but automatic worker-process recovery and cancellation for inference remain.
- Successful full Ultralytics training in the target Windows/Python 3.10/GPU environment is not validated here.
- Actual ONNX Runtime inference backend and parity validation remain. ONNX export is not equivalent to ONNX inference.
- LightGlue and PyCOLMAP integration remain. Existing OpenCV feature registration is retained.
- Vendor sensor adapters and radiometric accuracy require real DJI/FLIR/Sentera files, vendor reference output and licence review.
- Clean-machine Windows deployment/security acceptance remains.
- External company production connector remains deferred until the destination API/authentication contract is available.
