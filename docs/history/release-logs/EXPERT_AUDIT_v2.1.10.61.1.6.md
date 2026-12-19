# Multidiscipline source audit — v2.1.10.61.1.6

## Review statement

This is an AI-assisted review using separate senior-engineering lenses (raster/geospatial, thermal imagery, backend/API lifecycle, concurrency, security, resource use, Windows deployment and QA). It is not a human engineering-team review or certification, and no external reviewers were engaged. The previous source review covered roughly 27k lines of Python; this checkpoint adds focused review of the changed raster and lifecycle paths and broad syntax/compilation checks. It does not claim a literal human sign-off on every line.

## Finding A — high: palette-indexed raster misclassification

Rasterio `ColorInterp` enum values were identified using stringification. In the tested Rasterio runtime, `str(enum)` can produce the numeric value rather than the enum name. The palette detection branch could consequently miss the color table, leaving a palette-indexed thermal image rendered as grayscale. Bilinear resampling of palette indices can also create values that have no corresponding source palette entry.

**Resolution:** use `.name` to recognize the palette interpretation, load and preserve the color lookup table, and use nearest-neighbor for indexed palette tiles. Continuous-valued imagery remains bilinear. Regression tests now exercise ingestion, display-profile lookup and the actual native tile endpoint with a two-colour palette raster.

## Finding B — medium: deprecated and less explicit API shutdown hook

The FastAPI application used `@app.on_event("shutdown")`, which generated deprecation warnings and made the resource lifecycle less explicit.

**Resolution:** move cleanup to the application lifespan context. Shutdown signals the worker-reaper event and attempts graceful persistent-inference-channel shutdown. A `finally` block clears the process reference even when shutdown raises; failures are logged instead of aborting ASGI shutdown. Regression tests cover normal cleanup and a failing child stop.

## Cumulative previously addressed findings

- Hosted upload assembly/COG disk headroom, bounded disk streaming, incremental hashing, resumability and same-host cross-process locks.
- Body inspection limited to JSON path-bearing requests so binary uploads are not buffered into RAM by middleware.
- Worker process identity recheck before process-tree force escalation to avoid PID reuse.
- Strict COG source/destination symlink and reparse-point handling.
- Strict Origin tuple validation and explicit proxy-trust allowlists.
- Worker execution isolation, worker context path confinement, durable Co-Pilot approvals and request-injection fixes.

## Verification and residual risks

Focused tests: 106 passed. Python compile/AST checks and active version checks passed. The shared deployment preflight reports an unrelated `moviepy`/Pillow conflict and missing ONNX Runtime in the audit interpreter; target clean-install validation remains open. No RTX 4090, target Windows host, official MCP client, large production orthomosaic or labelled real-site dataset was available. Accuracy and production throughput must not be inferred from these synthetic/unit/integration checks.
