# Implementation log — v2.1.10.61.1.4

1. Tightened mutating-request Origin validation to require exact scheme, host and effective-port equality; rejected credential/query/fragment/path components outside the browser Origin serialization shape.
2. Added explicit Uvicorn forwarded-header trust configuration via `SOLARPV_TRUSTED_PROXY_IPS`; reject `*`, default-route CIDRs and non-IP entries; normalize/deduplicate overlapping entries.
3. Disabled forwarded-header trust in desktop mode. Documented reverse-proxy overwrite/trust requirements and exposed the setting in Docker Compose.
4. Corrected seven stale active version markers in the dataset builder and optional installers.

No existing tests were modified. Two new Origin tests and a new proxy-configuration test module were added.
