# SolarPV v2.1.10.64 — MCP transport and audit-path hardening

## Included

- Disabled HTTP redirect following in the MCP API client. Configured bearer credentials are sent only to the configured API origin and are not forwarded to redirect destinations.
- Disabled environment-proxy discovery for the local API client; connection routing is explicit.
- Added a 1 MiB request-payload limit and strict JSON serialization (`allow_nan=False`); retained the 2 MiB response limit.
- Restricted MCP API methods to the supported GET/POST/DELETE set and tightened API path validation.
- Hardened the JSONL audit append target: existing targets must be regular non-linked files; append uses no-follow/non-blocking/close-on-exec flags where available and verifies the opened file identity before writing.
- Synchronized launcher and optional-component installer version labels with v2.1.10.64.

## Validation

- `python -m compileall -q thermoai`: passed.
- Existing `tests/test_mcp_server.py`: 9 passed, 2 skipped.
- The two skipped tests require the optional official `mcp` SDK, which is not installed in this runtime. External host initialize/capabilities/tools/call and elicitation are not claimed as validated.
- Manual local HTTP test: 302 redirect rejected; redirected origin received zero requests.
- Manual client checks: unsupported HTTP method, >1 MiB request payload and non-finite JSON number rejected before dispatch.
- Manual filesystem check: FIFO audit target rejected without blocking.
- No test-suite files were modified.

## Limitations

- This release hardens the transport and local audit target but does not certify an external MCP host handshake. Install the optional SDK and test against supported desktop MCP clients in the target environment.
- Windows reparse-point/ACL behavior, remote HTTPS deployment, multi-host identity/RBAC, and production operations remain open.
- RTX 4090 benchmark, Windows installer execution, and representative-site acceptance remain target-environment work.
