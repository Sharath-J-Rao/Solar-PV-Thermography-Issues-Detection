# Implementation log — v2.1.10.46

## User constraints preserved
- Do not execute the test suite unless explicitly requested; no pytest command was run.
- Test-module edits were permitted after the implementation batch and duplication audit; changes are recorded below.
- No severity scoring/automation is required; PDF field notes remain advisory and severity-free.
- TensorRT remains optional; no TensorRT dependency was added.
- Preserve Poly/Thin-film training separation; thin-film hotspot-to-PID class ID 7 remapping remains on hold and inference-only if later authorized.
- Desktop remains default; hosted mode is opt-in.

## Implementation steps
1. Added bounded inference tile readers: one to four worker threads, each with its own persistent raster reader context; bounded prefetch up to four batches; stable source ordering; explicit cleanup on completion/cancellation/failure.
2. Added shared `raster_window_to_rgb()` for palette-indexed raster expansion and alpha/validity masking using the shared asset-wide display range.
3. Replaced duplicate palette rendering blocks in API preview, XYZ tile rendering and annotation overview with the shared helper.
4. Kept strict internal tile seam rejection; retained outer-boundary float epsilon only at the physical orthomosaic perimeter.
5. Added `.dockerignore` rule for `docs/history/` and moved previous root-level historical logs into `docs/history/release-logs/` (preserved in ZIPs, excluded from Docker context).
6. Updated active package, installer, launcher and generated-dataset version metadata to 2.1.10.46.

## Duplication audit
- No duplicate API route registrations were found in the route scan.
- No byte-identical Python modules were found.
- Repeated names such as `__init__`, `load`, `read_window`, `__call__` and `get_indexes` are class methods or nested readers in distinct scopes, not duplicate module-level definitions.
- Consolidated actual repeated raster palette conversion into `raster_window_to_rgb()`.
- Root release-log clutter was archived; active operational docs remain at the root.

## Test-related changes (not executed)
- `tests/test_audit_pdf_followup.py`: chunk upload success/SHA validation, missing chunk rejection, invalid raster rejection, static UI packaging, reader configuration bounds.
- `tests/test_raster_display_parity.py`: palette-index conversion and alpha-mask handling through the shared display helper.
- These are source edits only. The suite was not run and no pass/fail count is claimed.

## Package checks
- ZIP structure/CRC and SHA-256 are packaging integrity checks only; they do not validate runtime behavior.
