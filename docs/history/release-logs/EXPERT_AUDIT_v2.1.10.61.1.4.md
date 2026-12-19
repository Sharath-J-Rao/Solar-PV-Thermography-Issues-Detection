# Multidiscipline audit checkpoint — v2.1.10.61.1.4

This is an AI-assisted multidisciplinary source review, not a human engineering-team sign-off or certification. Review lenses: application security/CSRF, reverse-proxy deployment, backend/API behavior, Windows/Linux operations, resource management and regression QA.

## Finding — medium/high: same-host cross-scheme Origin could be accepted

The prior check compared Origin host and port but omitted scheme. A forged `http://host:443` Origin could match an HTTPS request's host/port tuple. Non-browser clients could also supply credential/path/query components that are not part of browser Origin serialization.

**Resolution:** compare normalized scheme, hostname and effective port; reject credentials, path (except empty or `/`), query and fragment; add regression tests for cross-scheme same-port rejection, malformed Origin rejection and a valid same-origin write.

## Finding — medium: reverse-proxy trust was implicit

Hosted mode relied on Uvicorn defaults for forwarded headers. Deployments behind a reverse proxy need a trusted peer list for the ASGI scheme to represent the external HTTPS request. Broad trust can let arbitrary clients assert the request scheme/client address.

**Resolution:** add explicit `SOLARPV_TRUSTED_PROXY_IPS`, validate addresses/CIDRs, reject wildcard and default-route networks, configure Uvicorn explicitly in hosted mode, and disable forwarded-header handling in desktop mode. Document proxy header overwrite requirements.

## Finding — medium: version markers drifted across optional installers

Deployment preflight found stale markers in `dataset_builder.py` and six optional-component installers, despite the package and primary launcher having advanced.

**Resolution:** synchronize the seven active markers and confirm preflight's version-consistency check passes.

## Validation boundaries

42 targeted regressions passed; compilation and AST parsing passed for 149 Python files. The deployment preflight's version check and application tree checks pass. The preflight overall remains blocked by the shared container's missing optional `onnxruntime` and unrelated `moviepy`/Pillow conflict. A real reverse-proxy/HTTPS setup and target-host verification remain required.
