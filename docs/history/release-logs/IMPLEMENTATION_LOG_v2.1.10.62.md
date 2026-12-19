# Implementation log — v2.1.10.62

## Scope

Main implementation release for Batch 4 — AI and automation: MCP Co-Pilot, external MCP host tooling, and AI-assisted training lifecycle.

## Source changes

1. Extended `thermoai/mcp_server.py` with API-backed Co-Pilot chat, conversation continuity, individually elicited approval for each pending mutation, AI training recommendation, and separately confirmed recommendation start.
2. Reused the existing `/api/v1/train/ai/chat`, `/actions/execute`, and `/actions/decline` contracts. No new MCP-only mutation path bypasses the desktop/API validation.
3. Added path/credential sanitization for nested outputs and free-text replies. Approval messages show concise target names/operation details without exposing absolute paths; secret-like setting values are redacted.
4. Ensured actions unknown to an older MCP build are declined rather than left pending.
5. Added the explicit MCP Co-Pilot action allowlist parity test against `thermoai.ai_copilot.TOOLS - READ_ONLY_TOOLS`.
6. Added SQLite schema migration v13 for one-time AI training recommendation claims. Claim, completion and failure state are stored separately from the constrained recommendation status column.
7. Made AI recommendation start fail/cleanup logic consistent with the claims table, including the HTTPException path.
8. Added provider URL validation and redirect rejection in `thermoai/ai_provider.py`; no provider credential is forwarded through a redirect.
9. Updated `.github/workflows/ci.yml` to install the optional official MCP SDK v1 extra during the main test matrix.
10. Updated `docs/MCP_COPILOT.md`, `docs/AI_TRAINING_ADVISOR.md`, README and status for the completed implementation and remaining acceptance boundaries.
11. Bumped active application/package/installer/dataset-generator version markers to `2.1.10.62`.

## New/updated regression coverage

- MCP conversation-bound API calls, action-by-action approval, fail-closed elicitation, output sanitization and path-free approval messages.
- MCP mutation allowlist parity with the desktop Co-Pilot.
- Unsupported/newer-than-client action decline behavior.
- AI recommendation bounded output, explicit approval, dataset fingerprint recheck, concurrent single-use starts and claim failure cleanup.
- Provider URL validation and redirect refusal.
- SQLite schema version assertion updated from 12 to 13 for the new migration.

## Implementation result

Batch 4's source-level features are implemented. Real external-host interaction and target Windows acceptance remain verification tasks, not claimed passes.
