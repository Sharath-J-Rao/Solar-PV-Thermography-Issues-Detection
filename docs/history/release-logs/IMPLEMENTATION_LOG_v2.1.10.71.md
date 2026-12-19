# Implementation log — v2.1.10.71

This increment bundles the inference-runtime extraction already present in the v2.1.10.70 working tree with the audit-discovered runtime fixes and multi-process upload synchronization. Version identifiers were advanced only after these major changes were grouped into a release.

## Inference runtime boundary

`InferenceJobRunner` owns detector-job execution and `create_inference_runtime()` composes the persistent worker without API/FastAPI imports. The worker owns its store/settings/cache/runner/service lifetime and closes the adapter cache on shutdown. Route-level request validation and durable job creation remain in the API.

## FastAPI Request injection

`create_app()` intentionally imports FastAPI/Starlette lazily so headless workers do not require web-framework imports. With postponed annotations, function-local `Request` names were stored as strings and FastAPI evaluated them against module globals, turning `request` into a query parameter. The three affected route handlers now bind the concrete local `Request` type before FastAPI registers the route. A regression test covers integrations and raw attachment streaming; existing backup/restore cases exercise restore.

## Accelerator reservation ordering

Training/inference start routes now acquire the API dispatch guard before inserting the job/run row. The SQLite `BEGIN IMMEDIATE` job transaction remains the durable cross-process arbitration mechanism between training and inference. ONNX export holds the same process-local dispatch lock throughout export and performs a second active-job check after lock acquisition. The training launch `finally` path releases its process lock even when the dispatch guard rejects before a job row is inserted.

## Upload mutation serialization

A per-session lock file now coordinates requests across API processes on the same filesystem; the existing per-session `RLock` still handles threads. Chunk and complete handlers re-read the manifest after acquiring the lock. This prevents same-host workers from racing the stable temporary chunk/manifest paths or assembling while a chunk request is committing. It is not a distributed lock for multi-node storage.

## Regression coverage

Added focused tests for request injection, accelerator reservation races and cross-process upload lock behavior. No unrelated test suites were edited. The full broad suite was not run.
