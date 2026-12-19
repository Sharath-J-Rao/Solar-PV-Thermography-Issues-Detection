# Release notes — v2.1.10.61.1.11

Audit/progress release. Main implementation numbering remains reserved for v2.1.10.62+.

## Raster/palette validity correction

- Out-of-range, negative, fractional and non-finite palette indices no longer get clipped into a valid endpoint colour.
- Invalid palette samples are rendered as black and included as false in the inference validity mask, so they do not inflate the valid-pixel fraction.
- Palette-indexed rasters with incomplete embedded 256-entry colour tables now fail clearly rather than silently falling back to grayscale.
- Added a focused regression for negative, out-of-range, fractional and NaN palette indices.

## Training input memory guardrail

- Retains the RAM-aware prefetch factor for the custom folder-supervision OBB loader, with cgroup-aware Linux and native Windows/POSIX memory probes.
- `psutil` remains optional; the normal memory probe does not require it.
- Fixed the custom trainer logger import.

## Validation

138 focused regressions passed; one deployment-preflight test passed; 153 Python files parsed and compiled; all ten active version markers and Docker Compose YAML parsed successfully. The audit environment has no RTX 4090/pinned Ultralytics installation and cannot certify GPU throughput or full custom trainer integration.
