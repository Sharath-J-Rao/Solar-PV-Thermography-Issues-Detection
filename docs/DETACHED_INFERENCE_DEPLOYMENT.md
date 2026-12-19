# Independent inference worker — optional same-host production split

The default desktop and single-service hosted behavior remains unchanged. The inference service can now run in an **independent Docker container**, without importing FastAPI or starting a second web server, while the API continues providing the existing Detect & Review, Option 2, job status, event stream and review/export endpoints.

## Start the multi-service layout

From the repository root, prepare the environment values described in `HOSTED_DEPLOYMENT.md`, then run:

```bash
docker compose -f docker-compose.multi.yml up --build
```

For the legacy two-service overlay (`api` + `inference-worker` only):

```bash
docker compose -f docker-compose.yml -f docker-compose.inference-worker.yml up --build
```

`docker-compose.multi.yml` sets `SOLARPV_INFERENCE_DISPATCH_MODE=external` for `api`, starts `inference-worker` (`python -m thermoai.inference_worker --database /data/app.sqlite3 --poll-queue`) and `training-worker` (`python run_training_worker.py --poll-queue --database /data/app.sqlite3 --app-home /data`), and shares the named `solarpv_data` volume. For local development overrides, layer `-f docker-compose.dev.yml`.

For the default desktop/single-service mode, keep `SOLARPV_INFERENCE_DISPATCH_MODE=local` (the default). It uses the existing serial warm process with stdin dispatch and keeps old installations working.

## Data, cancellation and correctness

The API and independent worker must share the exact same **local Docker volume**, including `/data/app.sqlite3`, uploaded images, orthomosaics, calibration, module vectors, models, application settings and output folders. The worker uses the existing SQLite owner-fenced claim primitive and the existing standalone `InferenceExecutionService` and `InferenceJobRunner`, preserving all three detection modes, canonical classes and review formats. Inference starts queued and the UI observes it through the same status/SSE API.

Unclaimed queued inference may be cancelled atomically. Running inference keeps the existing cooperative cancellation-file protocol. An API restart preserves queued external inference and does not use the API container's process table to declare an independently running worker dead. **If an independent worker is abruptly killed**, its claimed job may remain in `running`. An operator must first confirm the worker is no longer alive before safely retiring that claim; automatic timeout-based re-execution risks duplicate GPU work and output corruption.

## Deliberate limitations

This is **one-host, shared-local-volume process detachment**, suitable for separate containers on a single Docker host. It is **not yet** a production cross-host remote inference protocol: SQLite must not be used as a distributed queue over an unreliable/NFS-backed filesystem. Hosting the worker on a different machine requires an authenticated remote queue, object-storage-backed immutable inputs/results, reliable status and cancellation propagation, trusted worker credentials, and robust crash recovery. These are separate unimplemented production milestones.

No Supabase integration or dependencies are required or included. GPU passthrough and accelerator drivers depend on deployment infrastructure; no hardware-performance or accuracy certification is implied by CI. Real thermal orthomosaic, raw-image registration, image ZIP roundtrip, cancellation and review persistence need representative site acceptance before declaring production readiness.
