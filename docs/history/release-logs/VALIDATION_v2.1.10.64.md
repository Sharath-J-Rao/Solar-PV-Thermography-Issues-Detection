# Validation — v2.1.10.64

- Python compilation (`python -m compileall -q thermoai`): PASS.
- Existing MCP regression suite: 9 passed, 2 skipped (official protocol tests require optional `mcp` package, unavailable here).
- Redirect simulation: PASS; redirect response is rejected and the redirected server receives no request.
- API request guards: PASS; unsupported HTTP method, request body over 1 MiB, and non-finite JSON numbers are rejected.
- Audit path special-file guard: PASS; FIFO target rejected without blocking.
- No test-suite files were edited or added. No broad suite was run.
- External MCP initialize/capabilities/tools/call/elicitation acceptance is NOT certified.
- Windows installer execution, Windows reparse-point behavior, remote deployment, RTX 4090 performance, and representative-site acceptance are NOT certified.
