# Implementation gaps — v2.1.10.59

## Closed in this increment
- All Windows package install scripts target the private `<application-folder>/venv` and use `<application-folder>/cache/pip` for persistent pip downloads/build wheels.
- Added a dedicated MCP installer targeting the same private environment; the API now exposes that installer command and cache location.
- Added an independent active-job polling/reconnect path for the Metrics sub-tab when the normal page monitor is not attached.

## Still pending
- AI Co-Pilot actions remain wired to existing API paths but require live provider and UI integration tests; pause/resume and autonomous source-code modification remain unsupported.
- Detection run settings are not yet reliably inherited from current UI selections when detection is started from chat.
- MCP protocol handshake and permission-aware external-host workflow still require validation with supported MCP clients; process-presence is not a protocol handshake.
- Training metrics are epoch-level results read from `results.csv`; per-batch streaming telemetry is not implemented.
- Worker process separation, independent API/inference/training lifecycles, crash recovery, timeouts, restart-safe cancellation, production queue/broker, cloud storage, OIDC/RBAC and hosted monitoring remain incomplete.
- Raster concurrency/multiband audit, upload resume/recovery/quotas, geospatial outer-edge/tile validation, directory indexing, Geo-NMS/camera-pose suppression, multi-view consensus, hard-negative mining, thermal normalization, accuracy benchmarks and broad deployment acceptance remain pending or partial.
- Windows installation scripts, live MCP client protocol, CUDA/GPU training, large-site datasets and end-to-end acceptance must be exercised on the target machine before production claims.

See the supplied `IMPLEMENTATION_GAPS_v2.1.10.54.md` and the prior versioned gap notes for detailed subsystem boundaries.
