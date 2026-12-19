# Implementation log — v2.1.10.63

## P1: persistent Co-Pilot approval tokens

### Gap addressed

Co-Pilot mutation approvals were held in a process-local Python dictionary. An approval could therefore become unresolvable if the UI request was routed to another API worker or if the server restarted during the 10-minute approval period. The process-local dictionary also made pending attachment retention invisible to other workers.

### Implemented

- Added `PendingActionLedger`, a separate small SQLite database stored under the validated application home.
- Store only SHA-256 token digests; raw random approval tokens are returned to the UI and are never written to disk.
- Store the allowlisted action name, bounded JSON arguments, and UTC creation/expiry timestamps.
- Consume with `BEGIN IMMEDIATE`, select and delete in one transaction, enforcing at-most-once approval across processes that share the application directory.
- Persist decline removal and protected attachment-ID lookup, so retention cleanup honors actions staged by another process.
- Prune expired entries on startup and each ledger read/write path; cap outstanding entries at 100.
- API routes now use the persistent ledger; the helper's in-memory fallback remains for isolated helper tests and non-API use.
- Detection reclassify/exclude continues to use the existing detection review-event log; manual add/revise uses reviewed-missed-issue event history.

### Validation

- `python -m py_compile thermoai/ai_copilot.py thermoai/api.py`: passed.
- `PYTHONPATH=. python -m pytest -q tests/test_ai_copilot_inheritance_and_cleanup.py tests/test_ai_chat_history.py`: 7 passed.
- Manual API restart test: stage `change_setting` approval in app instance A, execute from app instance B against the same app home, then verify replay is rejected.
- No test files under `tests/` were changed.
