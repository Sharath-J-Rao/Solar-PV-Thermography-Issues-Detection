# Release notes — v2.1.10.61.1.5

## Audit fixes bundled

### Origin and reverse-proxy trust
- Mutating browser requests now compare Origin scheme, host and effective port, and reject credentialed/path/query/fragment Origin values.
- Added `SOLARPV_TRUSTED_PROXY_IPS`; only explicit IP addresses/CIDRs are accepted. Wildcard trust and default-route networks are rejected and overlapping entries are normalized.
- Hosted Uvicorn trusts forwarded headers only from this allowlist; desktop mode disables forwarded-header processing. Docker Compose and hosted deployment guidance expose the setting.

### COG filesystem and argument safety
- Check source path components before resolving the caller-supplied path, preventing `.resolve()` from erasing evidence of a symlink source.
- Reject linked/reparse components in both source path and destination directory.
- Reject linked destination files, including dangling symlinks, and require an absent destination or a regular non-linked file.
- Require `blocksize` to be a real integer multiple of 16 in the supported range; fractional values and string coercion are rejected instead of silently truncated.

### Release integrity
- Synchronized package, launcher, dataset-generator and optional installer version markers across all ten active files.

## Regression coverage
- Origin scheme/shape tests and trusted proxy parsing tests.
- COG source symlink, destination-directory symlink, dangling destination symlink and strict block-size tests.
- No existing regression tests were edited; new test cases were added.

## Remaining acceptance
- Actual HTTPS reverse-proxy topology and Windows reparse-point behavior still require target-host testing.
- RTX 4090 benchmark, production orthomosaic throughput/accuracy and multi-node storage acceptance remain open.
