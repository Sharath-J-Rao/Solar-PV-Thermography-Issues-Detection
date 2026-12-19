# Roadmap implementation status — v2.1.10.71

## v2.1.10.71 major increment

- Inference job execution extracted into a framework-independent runner and directly composed by the persistent inference worker.
- Fixed lazy FastAPI Request annotation binding for three routes.
- Closed training/inference vs ONNX-export reservation race and fixed rejected-start lock cleanup.
- Added same-host cross-process upload-session locking and stale-manifest revalidation.
- Reconciled active version metadata and hosted upload documentation.

## Cumulative increments

- v2.1.10.61: training live-metrics hot path and CUDA-aware DataLoader workers.
- v2.1.10.62: resumable hosted-upload status and stored-manifest validation.
- v2.1.10.63: persistent single-use Co-Pilot approval ledger.
- v2.1.10.64: MCP transport/redirect/payload/audit-path hardening.
- v2.1.10.65: training worker context and per-job path validation.
- v2.1.10.66: application-home-confined worker artifact cleanup.
- v2.1.10.67: originating-conversation binding for pending Co-Pilot approvals.
- v2.1.10.68: durable terminal state on early training-worker failures.
- v2.1.10.69: lazy FastAPI/Starlette import for headless inference workers.
- v2.1.10.70 worktree: inference adapter cache and direct framework-independent inference runtime/runner extraction.
- v2.1.10.71: audit fixes, process-safe upload locking, version-integrity and current documentation.

## Remaining work

See `IMPLEMENTATION_GAPS_v2.1.10.71.md`. Hardware, Windows, external host, real-site accuracy and multi-node production acceptance remain open.
