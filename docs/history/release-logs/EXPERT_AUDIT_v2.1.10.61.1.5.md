# Multidiscipline audit checkpoint — v2.1.10.61.1.5

AI-assisted multidisciplinary review, not a human expert panel sign-off or certification. Review lenses: security/CSRF, reverse-proxy deployment, raster/COG processing, filesystem safety, resource management, Windows/Linux operations, architecture and regression QA.

## Finding 1 — medium/high: cross-scheme Origin acceptance
The preceding middleware compared host and effective port but omitted scheme, allowing a forged explicit-port Origin to match a request across HTTP/HTTPS.
**Fix:** exact scheme/host/port comparison and rejection of username/password/path/query/fragment components; regressions cover bypass and valid same-origin behavior.

## Finding 2 — medium: implicit reverse-proxy trust
Hosted startup relied on Uvicorn defaults for forwarded headers, leaving deployment topology implicit and making HTTPS scheme interpretation depend on process environment.
**Fix:** explicit `SOLARPV_TRUSTED_PROXY_IPS`, strict IP/CIDR parsing, wildcard/default-route rejection, deduplication, hosted Uvicorn wiring and desktop proxy-header disablement. Proxy must overwrite forwarded headers.

## Finding 3 — medium: COG source symlink check occurred after resolve
The converter resolved the source path before calling `is_symlink()`, so the check examined the target path instead of the caller-supplied symlink. Destination directory ancestors also lacked the same strict path-component rejection.
**Fix:** validate unresolved source and destination path components using the shared filesystem guard before resolving/opening; reject symlink/reparse targets and dangling destination links. Strictly validate COG blocksize input.

## Finding 4 — release integrity: stale active version markers
Deployment preflight identified stale markers in the dataset generator and optional installers.
**Fix:** synchronize all ten active package/build marker files.

## Validation boundary
The combined focused test result and compile/AST/package checks are recorded in `VALIDATION_v2.1.10.61.1.5.md`. The shared environment's missing ONNX Runtime and unrelated moviepy/Pillow dependency conflict prevent a fully green deployment preflight. Target Windows reparse behavior and real HTTPS proxy acceptance remain open.
