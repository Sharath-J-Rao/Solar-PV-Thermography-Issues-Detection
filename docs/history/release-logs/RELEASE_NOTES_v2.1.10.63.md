# SolarPV v2.1.10.63 — Persistent Co-Pilot action approvals

## Included

- Added an application-local SQLite ledger for short-lived Co-Pilot action approvals.
- Persisted only SHA-256 digests of opaque approval tokens, never the raw token.
- Made approval consumption atomic and single-use across API processes sharing the application directory.
- Kept a 10-minute default approval lifetime and bounded the ledger to 100 live actions. Expired actions are pruned during startup and normal ledger operations.
- Kept staged attachment IDs protected from retention cleanup until an action is consumed, declined, or expires.
- Retained existing per-detection audit records from the review-event and reviewed-missed-issue event tables.

## Validation

- Existing Co-Pilot attachment/context and chat-history tests: 7 passed.
- Manual ledger check: token staged, readable by a newly created ledger instance, consumed once, replay rejected, and decline removes the token.
- Manual API restart check: a proposed setting change was staged in one app instance and executed in a fresh app instance; replay was rejected with 404.
- Python syntax compilation passed.
- No test-suite files were modified; no broad suite was run.

## Limitations

- The ledger is local to a shared application directory; it is not a distributed authorization service or a user/tenant identity boundary.
- Production live-provider validation, multi-host deployment, and external authentication/RBAC remain open.
