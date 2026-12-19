# Roadmap implementation status — v2.1.10.72

## v2.1.10.72 major increment

- Extracted the training execution workflow into a framework-independent job runner.
- Reworked the training child to compose SQLite/settings/runner directly with no API or ASGI application construction.
- Hardened the worker database path boundary, including linked/reparse paths and post-create revalidation.
- Changed CUDA AutoWorkers to respect process CPU quota/affinity and Windows worker caps.
- Added regression coverage and measured the lower worker startup composition overhead.

## Cumulative increments

- v2.1.10.61: training telemetry throttle and CUDA worker defaults.
- v2.1.10.62: resumable hosted-upload status.
- v2.1.10.63: durable Co-Pilot approval ledger.
- v2.1.10.64: MCP transport/redirect/payload hardening.
- v2.1.10.65–.68: worker context/cleanup, conversation-bound approvals and early-failure persistence.
- v2.1.10.69–.70 worktree: headless inference import, adapter-cache and inference runner extraction.
- v2.1.10.71: audit fixes, accelerator reservation, process-safe upload locking and release integrity.
- v2.1.10.72: direct training runtime, path confinement and CPU-quota-aware worker selection.

## Remaining work

See `IMPLEMENTATION_GAPS_v2.1.10.72.md`. RTX 4090, Windows, real-site accuracy, MCP host, multi-node and production operations acceptance remain open.
