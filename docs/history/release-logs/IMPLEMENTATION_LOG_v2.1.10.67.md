# Implementation log — v2.1.10.67

## P1: bind action approvals to their originating Co-Pilot conversation

### Gap addressed

Approvals survived process restarts and were single-use, but the persisted token record did not identify which Co-Pilot conversation created it. A token copied from one chat thread could be submitted from another thread on the same installation.

### Implemented

- Added `conversation_id` to pending action ledger records.
- Validate/normalize conversation IDs as UUIDs on ledger create, consume and decline.
- Require the conversation ID on execute and decline API request models.
- Match token hash and conversation before consume/decline. A mismatch leaves the pending token available to its original conversation.
- Capture the action card's source conversation ID in the UI and send it with both button requests.
- State-changing tool calls without an existing conversation ID are not staged.
- Migrate older SQLite ledgers by adding the field and deleting unbound pending approvals; no legacy action is silently adopted into a conversation.

### Validation

- `python -m compileall -q thermoai`: passed.
- Existing `tests/test_ai_copilot_inheritance_and_cleanup.py` and `tests/test_ai_chat_history.py`: 7 passed.
- Manual ledger check: mismatched conversation rejected without consuming token; matching conversation consumed once; replay rejected; mismatched decline refused.
- Manual SQLite migration check: unbound legacy rows deleted and column added.
- No files under `tests/` were changed.

### Not certified

Conversation IDs are client supplied and are not an authentication mechanism. Real user identity, secure session cookies, CSRF defenses for hosted deployments, tenant isolation, RBAC and multi-host authorization remain separate requirements.
