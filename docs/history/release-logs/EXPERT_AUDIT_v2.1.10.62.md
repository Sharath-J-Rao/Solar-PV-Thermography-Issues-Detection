# Multidisciplinary expert-lens audit — v2.1.10.62

This is an AI-assisted source review using separate engineering lenses, not a sign-off from external human engineers.

## Review lenses

### 1. MCP protocol and integration

- Verified the stdio server keeps API application creation out of the MCP process.
- Verified all API calls use a bounded allowlisted HTTP client, redirects are rejected, environment proxies are disabled for MCP API-token traffic, and outputs are bounded.
- Verified the Co-Pilot tool bridge uses the same conversation/action APIs as the desktop UI.
- Verified each mutating action is individually elicited; a missing or declined approval does not execute it.
- Added an allowlist parity regression to detect drift between desktop Co-Pilot mutations and MCP support.
- Official MCP protocol tests are configured to execute in CI through `.[mcp]`, but could not execute locally because the SDK is absent and this environment has no package network.

### 2. AI workflow and training safety

- AI advisor output stays within the four-field numeric parameter allowlist.
- Dataset summary is generated locally; only aggregate counts reach the provider, not images/raw labels.
- MCP requests consent before dataset/provider use and separately asks before training starts.
- Dataset fingerprint is rechecked before start.
- Concurrent recommendation starts are protected by SQLite single-use claims and migration v13.
- Failure handling uses claim-table state and does not attempt invalid intermediate recommendation status values.

### 3. Provider credentials and URL handling

- Provider base URL rejects unsafe schemes, credentials, query/fragment, invalid ports, backslashes and traversal components.
- Provider redirects are rejected before credentials can be forwarded to a different origin.
- MCP-returned free text is scrubbed for embedded local filesystem paths and credential-like assignments.

### 4. API, persistence and concurrency

- Reused existing persisted conversation and action-token stores; no parallel MCP-only mutation ledger was introduced.
- Verified single-use claim is transaction-protected and a concurrent start regression allows exactly one queued job.
- Updated schema migration assertion from v12 to v13.

### 5. UI/host consent and usability

- Approval prompts include target basenames, job/detection IDs and substantive setting/class changes, while absolute paths and secret-like values are hidden.
- MCP host must pass the returned conversation UUID to maintain a multi-turn Co-Pilot session.

## Findings fixed during this pass

1. Recommendation status updater allowed `starting`/`failed`, although its table CHECK constraint accepts only proposed/started/rejected. The updater now matches the schema; the transient claim is stored in the separate claims table.
2. An HTTPException from the training launcher could leave a single-use claim in `starting`; failure cleanup now updates the claims table unconditionally and idempotently.
3. Co-Pilot free-text replies could contain embedded absolute paths/credential-like assignments; MCP responses now scrub these strings.
4. Approval prompts could expose path/secret values or omit the exact class/source being changed; prompts now show concise target identity, redact secrets and normalize control characters.
5. A pending action unknown to an older MCP version could remain alive until expiry; unsupported actions are now declined safely.
6. Provider URL backslash handling was incomplete; raw backslashes/control characters are rejected.
7. CI previously omitted the optional MCP SDK, which would keep official protocol tests skipped; the main CI test install now includes the MCP v1 extra.

## Validation limits

Focused Batch 4/API/store/lifecycle tests: 51 passed, 2 skipped locally (MCP SDK unavailable). Supplemental worker/runtime checks: 60 passed, 3 skipped (Ultralytics unavailable); dataset-index migration checks: 4 passed. A full-suite run did not finish inside the environment time limit; a stale schema expectation was fixed during that run. No RTX 4090, supported Windows desktop, live external MCP host, OIDC/RBAC deployment, or labelled production site dataset was available. This review does not establish production readiness or human expert sign-off.
