# CP0297 — MCP maintenance and QGIS transfers

Approval-gated MCP storage/cache/restart tools, redacted QGIS transfer telemetry, parallel paired HTTPS downloads and verified Range fallback. Targeted live regression run passed; actual network transfer timing and connector rediscovery pending.

- Storage diagnostics and cache cleanup through authenticated MCP; explicit approval and existing active-job guards.
- Supervised backend restart and status tools, with nested MCP request accounting.
- QGIS direct HTTPS mission links are fetched together; checked Range responses and single-stream fallback.
- Redacted transfer status reports receipt, cached/downloaded bytes, duration and throughput.
- Existing fallback uploads are chunked, verified and resumable; actual transfer durations depend on source size and network.
- QGIS plugin unchanged.
- Verified chunked uploads report end-to-end throughput; 4 MiB final assembly blocks reduce overhead while retaining SHA-256 verification.
