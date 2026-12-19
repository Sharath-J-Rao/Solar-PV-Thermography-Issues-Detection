# Implementation log — v2.1.10.64

## P1: MCP transport and audit-path safety

### Gap addressed

The MCP bridge's urllib opener followed redirects by default. If a trusted endpoint redirected a request, a bearer Authorization header could be forwarded to the redirect target. Its audit file also relied on path checks without guarding against a special-file replacement such as a FIFO, which could cause a blocking open.

### Implemented

- Added a redirect handler that refuses all redirects. A redirected request fails closed with the API's HTTP status; no second-origin request is made.
- Disabled environment-proxy auto-configuration for the bridge opener.
- Set a 1 MiB JSON request ceiling, kept the 2 MiB response ceiling, and reject NaN/Infinity during serialization.
- Allowed only the MCP bridge's supported HTTP methods (GET, POST, DELETE) and rejected suspicious path strings before dispatch.
- Required existing audit targets to be regular, non-linked files and added non-blocking/no-follow/close-on-exec flags where available.
- Verified the opened audit descriptor is regular and still identifies the configured path before appending.
- Updated active launch/installer version strings to v2.1.10.64.

### Validation

- `python -m compileall -q thermoai`: passed.
- `PYTHONPATH=. python -m pytest -q tests/test_mcp_server.py`: 9 passed, 2 skipped because the optional `mcp` SDK is absent.
- Manual HTTP redirect check: origin received one request, redirected target received zero.
- Manual payload/method checks: unsupported method, payload over 1 MiB, and NaN serialization were rejected before network dispatch.
- Manual audit-path check: FIFO path rejected without blocking.
- No files under `tests/` were modified.

### Not certified

The official MCP SDK protocol tests and external host initialization/elicitation remain unverified in this runtime. This release is not a claim of full MCP client compatibility or hosted security certification.
