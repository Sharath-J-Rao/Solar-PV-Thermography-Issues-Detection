# Implementation log — SolarPV v2.1.10.34

## Starting point

Built from the in-session v2.1.10.33 worktree, which itself carries forward the tested v2.1.10.32 code and the active module-technology/dataset/worker changes. The final distributable is versioned 2.1.10.34.

## Implementation details

### Job progress streaming

- Added `/api/v1/jobs/{job_id}/events/stream` as a Server-Sent Events stream over persisted `job_events`.
- Emits a current snapshot, accepts `Last-Event-ID` / `after_id`, replays bounded events, sends heartbeat comments, respects client disconnects and closes after terminal job state.
- Client UI uses EventSource first with reconnection/watchdog behavior and falls back to the existing status polling path.

### Port-resilient local startup

- Probes the default port for both the SolarPV health identity and HTML UI before reusing an existing server.
- Pre-binds the preferred loopback port or an OS-assigned free loopback port and passes the socket to Uvicorn, avoiding a port-selection/startup race.
- The browser is opened only after both health and root UI checks succeed.

### Inference phase telemetry

- Added `PhaseTelemetry`, based on `time.monotonic()`, to aggregate multiple intervals under the same phase name.
- Live phase timings are added to persisted progress; final timing is included in the completed inference result as `stage_telemetry`.
- Telemetry errors are not allowed to interrupt inference; the timing helper only handles numeric timestamps and JSON-safe data.

### Disk-space guardrails

- Added a reusable free-space check that supports a not-yet-created output directory by checking its nearest existing parent.
- Image-detection ZIP generation estimates space for original images, rendered JPEGs and overhead, then requires that estimate plus a safety reserve before starting the temporary render/archive workspace.
- Added a configurable preflight warning for low free space; it is non-blocking and does not fail otherwise-valid deployments.

### Deployment integrity

- Optional CUDA ONNX Runtime installer is now part of the source-tree required-file and version-consistency checks. It remains optional to install and mutually exclusive with other ONNX Runtime distributions.
- Version markers updated to 2.1.10.34 in package metadata, launchers, active installer scripts, UI, and generated dataset YAML header.

### Existing active work carried forward

- Headless inference worker host and persistent serial child process with adapter-cache reuse.
- Bounded parallel raw-frame registration (maximum four threads, default two).
- Recursive folder-based Make Dataset discovery and validation.
- Separate `Training Data/Datasets/poly` and `Training Data/Datasets/thin_film` technology folders; technology is part of the training supervision-group identity to prevent cross-technology Mosaic/MixUp/CutMix partner selection.
- Required module type before inference; thin-film/poly exclusion rules; mixed-site warning; mixed remains valid for inference but not a single combined training dataset.

## Tests

Focused regression command covered 11 test modules and reported `66 passed, 10 warnings`. The full pytest suite is intentionally not run in .34; it is due at .35 under the user's requested every-five-minor-version cadence.
