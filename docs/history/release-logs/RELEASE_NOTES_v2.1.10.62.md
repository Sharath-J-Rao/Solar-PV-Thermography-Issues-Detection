# Release notes — v2.1.10.62

## Batch 4: AI and automation

This main implementation release completes the source-level Batch 4 AI and automation work.

### MCP Co-Pilot and external host tools

- Added `solarpv_copilot_chat` over the existing persisted SolarPV Co-Pilot chat/action API.
- The MCP process reuses the server's conversation UUID and persistent message history. Hosts should pass the returned `conversation_id` on subsequent turns.
- Read-only Co-Pilot tools execute against the real application state. Every proposed state mutation is separately presented to the MCP host through explicit elicitation before the conversation-bound action token is executed.
- Supported mutation actions include settings changes, training/detection starts, job cancellation/pause/resume, and detection add/reclassify/exclude review operations.
- Unsupported actions from a newer desktop/API build are declined instead of being left pending. MCP responses remove action tokens, local paths and credential-like strings.
- Approval prompts identify the target dataset/asset, job/detection, class change or setting value while avoiding absolute path disclosure and redacting secret-like setting values.
- Added MCP tools for AI training recommendations and confirmed start of a saved recommendation.
- Direct training/inference/job lifecycle MCP tools remain individually approval-gated and fail closed when the host cannot elicit approval.
- CI's standard test installation now includes the official MCP SDK v1 extra, so the in-memory protocol/elicitation tests run in CI rather than being skipped.

### AI-assisted training lifecycle

- AI recommendations remain restricted to validated `epochs`, `batch`, `imgsz_h`, and `imgsz_w` parameters.
- Dataset inventory and label quality are computed locally. Only aggregate image/class/label counts are sent to the configured AI provider; images and raw labels are not uploaded.
- MCP asks for consent before the API inspects the selected dataset and sends aggregate statistics to the provider.
- Starting a recommendation requires a separate explicit approval. The API rechecks the dataset fingerprint and allowlisted values before using the normal training worker.
- Added SQLite schema migration v13 with a transaction-protected single-use claim so concurrent approval requests cannot start duplicate jobs.
- Corrected claim failure handling to use the claims table state rather than attempting unsupported intermediate states in the constrained recommendation status column.

### Provider and approval safety

- Provider base URLs reject unsafe schemes, external plaintext HTTP, URL credentials, query/fragment components, invalid ports, backslashes and path traversal.
- Provider HTTP redirects are not followed, preventing API credentials from being forwarded to another origin.
- Co-Pilot free-text replies and action errors are scrubbed for embedded local paths and credential-like assignments before returning to MCP hosts.
- Approval prompts normalize control characters and redact secret-like setting values.

### Documentation and CI

- Updated MCP and AI training advisor documentation to describe the actual allowlisted tool/approval workflow and the distinct data-transfer consent steps.
- Added provider URL/redirect security tests, MCP sanitizer/approval-prompt tests, allowlist parity tests, unsupported-action decline tests and AI recommendation concurrency/failure tests.
- The dataset-index migration assertion now expects SQLite schema version 13.

## Validation boundary

- Focused Batch 4, API, store and lifecycle regressions: 51 passed, 2 skipped locally.
- The 2 skipped tests are official MCP protocol tests because the optional `mcp` SDK cannot be installed in this offline runtime. CI now installs `.[mcp]` so those tests execute there.
- A wider full-suite attempt did not finish within the environment's execution limit. One stale schema-version test expectation was corrected; no full-suite green result is claimed.
- No real external desktop MCP host, supported Windows installation, multi-user identity provider, hosted OIDC/RBAC environment or RTX 4090 was available for acceptance testing.

## Remaining product acceptance

This release completes the Batch 4 source implementation. It does not complete account authentication/RBAC/tenant isolation, real external-host handshake acceptance, Windows installer acceptance, RTX 4090 benchmarking, production multi-node hosting, or real-site precision/recall validation. These remain tracked in `IMPLEMENTATION_GAPS_v2.1.10.62.md`.
