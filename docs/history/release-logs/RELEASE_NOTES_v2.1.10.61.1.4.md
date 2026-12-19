# Release notes — v2.1.10.61.1.4

## Security and deployment boundary

- Fixed same-host/same-port cross-scheme Origin acceptance. Origin validation now compares the scheme as part of the origin tuple and rejects credentialed, path-bearing, query-bearing and fragment-bearing Origin values.
- Added `SOLARPV_TRUSTED_PROXY_IPS`, validated as explicit IP addresses/CIDRs. Wildcard trust and default-route networks are rejected; redundant entries are normalized away.
- Hosted Uvicorn now receives the explicit trusted-proxy allowlist. The default trusts loopback only; deployments behind another reverse proxy must configure the proxy IP/CIDR.
- Desktop mode disables Uvicorn forwarded-header processing because it binds only to loopback and is not designed to sit behind a proxy.
- Updated the dataset generator and all optional-component installer version markers to match the package/launcher version.

## Added regression coverage

`tests/test_run_api_hosted_proxy.py` covers loopback defaults, explicit IPv4/IPv6 networks, empty disablement, wildcard/default-route rejection, and malformed entries. `tests/test_annotation_image_overview.py` covers the cross-scheme same-port bypass, malformed Origin components and valid same-origin requests.

## Known limitations

- The reverse-proxy trust policy has been unit-tested against the installed Uvicorn proxy-host parser; a real HTTPS reverse-proxy deployment still requires host acceptance.
- This audit environment does not contain `onnxruntime`; deployment preflight therefore cannot verify the CPU provider here. It also reports a pre-existing `moviepy`/Pillow dependency conflict in the shared container. Neither dependency issue is resolved by this source patch.
- No RTX 4090 or production Windows/hosted environment was available.
