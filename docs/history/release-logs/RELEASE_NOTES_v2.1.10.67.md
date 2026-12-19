# SolarPV v2.1.10.67 — Conversation-bound Co-Pilot approvals

## Included

- Every persistent Co-Pilot approval is now bound to the browser-local conversation UUID that created it.
- Execute and decline requests must include the same conversation UUID; a token submitted from another conversation is rejected.
- A conversation mismatch does not consume or delete the legitimate pending token, so the original conversation can still approve/decline it.
- The Co-Pilot UI captures the source conversation ID with each action card and sends it with approval/decline requests.
- The SQLite ledger migrates the conversation field and invalidates previous unbound pending approvals (they are short-lived ephemeral state).
- State-changing actions from clients that do not provide a valid saved conversation are not staged.

## Validation

- `python -m compileall -q thermoai`: passed.
- Existing Co-Pilot/chat regression tests: 7 passed.
- Manual ledger test: wrong conversation cannot approve or decline; correct conversation can consume once; replay rejected.
- Manual migration test: legacy unbound approval rows invalidated and schema extended.
- Request schema check: action execute/decline payloads require a conversation ID.
- No test-suite files were modified. The broad suite was not run.

## Security scope and limitations

- Conversation binding is an accidental/cross-thread use safeguard. The conversation UUID is browser-generated and client supplied; it is **not** user authentication, a cryptographic browser session, tenant isolation or RBAC.
- Multi-user hosted authorization, CSRF/session identity binding, multi-host token exchange and external identity-provider integration remain open.
