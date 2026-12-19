# Worker architecture status

## Verified baseline in v2.1.10.69

- run_training_worker.py creates a training runtime directly and does not call
  create_app().
- thermoai/worker_runtime.py creates the inference runtime directly and does not
  import thermoai.api or an ASGI framework.
- The API launches inference and training as separate child processes. Inference
  uses a persistent command loop; training executes one persisted job per process.
- Both pipelines persist worker PID/identity metadata and terminal states. The API
  performs supervision, startup recovery, stale-process reaping, and bounded
  training cancellation-timeout enforcement.

## Current implementation increment

Training runtime construction now uses an explicit TrainingWorkerServices
dependency object rather than factory-local callbacks and a generic route-shaped
host. It owns its context, store, settings, run lock, snapshot/progress reporting,
dataset-path normalization, runs-directory resolver, negative-sample store
provider, and training-job execution entrypoint.

Training progress persists worker PID, process identity, start time, heartbeat
time, and health state.

## Remaining acceptance work

- Move worker process launch/supervision out of api.py into explicit
  training/inference orchestration services.
- Add independent inference and training health/readiness probes with stale
  heartbeat detection.
- Add explicit inference job timeout policy in addition to cooperative
  cancellation and training cancellation-timeout enforcement.
- Verify graceful shutdown, crash recovery, cancellation and timeout behavior on
  Windows as well as POSIX.
- Exercise API, inference worker, and training worker as separate processes in
  automated integration tests.
- Finish extracting all remaining API route families and their service providers;
  api.py is still larger than the target composition-only boundary.

No platform-level or real-data acceptance is claimed here.
