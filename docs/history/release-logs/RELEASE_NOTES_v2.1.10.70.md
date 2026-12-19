# SolarPV v2.1.10.70

## Inference adapter lifecycle extraction

- Added a dedicated, thread-safe `InferenceAdapterCache` service.
- Reuses a model adapter for identical runtime/model keys.
- Releases the previous adapter before loading a replacement, avoiding simultaneous old/new model residency.
- Leaves the cache empty when model creation fails or returns an invalid adapter/backend label.
- Releases the active model/provider adapter during persistent inference-worker shutdown.
- Logs adapter release failures without hiding the active job's primary result.

## Validation

- 23 selected existing inference-worker, service-boundary, and API-modularization tests passed.
- Python compilation passed for the application package and worker launchers.
- Manual cache lifecycle checks passed.
- No test-suite files were modified. The broad suite was not run.

## Known limitations

This increment extracts adapter cache/lifecycle only. Detection execution handler extraction and full API/worker separation remain incomplete. RTX 4090 throughput acceptance, Windows lifecycle checks, and real-site validation require the target environment.
