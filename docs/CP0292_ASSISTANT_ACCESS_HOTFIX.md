# CP0292 assistant access hotfix

The embedded remote allowlist omitted managed candidate evaluation, VLM status/cancellation, batch folder status, training-to-detection, review and visual pattern workflows. Publish those existing guarded operations and add a bounded, approval-gated micro scan. The desktop advisor exposes VLM status and candidate evaluation through its existing approval ledger. Generic REST, arbitrary object access, dependency installation and training-run deletion remain unexposed.

Also fix the offline DNS test fixture, update the MCP registration test and require the hardened XML parser in deployment preflight. Missing metadata dependencies are logged rather than silently treated as absent GPS. Local dependency installation could not reach the package registry; the real XMP test requires installed defusedxml.

The live source was patched through the authenticated MCP source editor; the server must be restarted to reload API routes and tool registrations. No plugin package was changed.
