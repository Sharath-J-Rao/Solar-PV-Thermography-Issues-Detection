# Multidiscipline source audit — v2.1.10.61.1.7

## Review scope

This is an AI-assisted multidisciplinary source review, not a human engineering-team sign-off. Separate review lenses were used for raster/geospatial correctness, thermal imagery, API lifecycle, concurrency/resource management, filesystem/security boundaries, Windows deployment and QA. The full archive has been parsed and compiled, with high-risk runtime paths receiving focused regression tests. No human reviewers were engaged and no claim of literal human review of every line is made.

## Finding — medium: worker reaper could survive application shutdown

The FastAPI lifespan handler signalled the retained-worker reaper but did not wait for the thread to exit. As a daemon thread, it could remain inside a database/store operation after ASGI shutdown completed.

**Resolution:** signal and bounded-join the reaper for up to four seconds. Log if it does not stop within that window and continue shutdown without an unbounded wait. The persistent inference worker is then stopped using the existing guarded cleanup path. Regression tests verify that the reaper has exited by the time lifespan teardown completes, including when inference-worker shutdown fails.

## Cumulative significant correctness/security fixes in this progress line

- Palette-indexed GeoTIFFs use enum-name detection and real LUT rendering; palette tile resampling is categorical/nearest-neighbor.
- FastAPI shutdown uses lifespan and guarded worker cleanup.
- Hosted chunk uploads use bounded disk streaming, incremental hashing, admission/completion headroom checks, resumability and same-host process locks.
- JSON-only path inspection keeps binary uploads streamed.
- Strict Origin scheme/host/port validation and trusted reverse-proxy CIDR handling.
- COG conversion rejects linked source/destination paths before GDAL I/O.
- Worker context path confinement and process creation-identity checks reduce path and PID-reuse risks.
- Training and inference worker code paths have been separated from API route hosting; earlier progress includes accelerator reservation and training telemetry improvements.

## Validation and remaining uncertainty

The selected regression suite passed 106 tests. Compileall, AST parsing, 10 version markers, Compose YAML and ZIP integrity passed. The audit interpreter's deployment preflight remains blocked by the unrelated `moviepy`/Pillow conflict and missing ONNX Runtime. No RTX 4090, supported Windows target, production-labelled thermal dataset, external MCP client, multi-node storage or 100 GiB test raster was available. Hardware throughput, production detection precision/recall and deployment interoperability are not certified.
