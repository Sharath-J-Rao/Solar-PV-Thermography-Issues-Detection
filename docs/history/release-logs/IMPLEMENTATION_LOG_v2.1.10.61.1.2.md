# Implementation log — v2.1.10.61.1.2

## Worker process-tree identity hardening

1. Changed missing process-creation identity from implicitly verified to unverified.
2. When identity is unavailable but a live `Popen` handle exists, stop only the root through that handle and report that whole-tree termination is unproven.
3. Recheck process creation identity immediately before Windows forceful `taskkill /F` escalation.
4. Recheck process creation identity immediately before POSIX `SIGKILL` process-group escalation.
5. Return explicit status when identity changes during the graceful phase; do not signal the potentially recycled numeric identifier.
6. Added regression tests for both platform escalation paths and missing-identity behavior.

No existing test cases were modified.
