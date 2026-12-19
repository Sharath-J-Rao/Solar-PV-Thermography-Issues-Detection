# Solar PV Thermography Detection App v2.1.10.11

## Scope
Production hardening and regression corrections on top of v2.1.10.10. This is a minor increment; it preserves the existing application architecture, UI flow, canonical 41-class taxonomy, raw-image-primary Option 2 behavior, worker model, and advanced localization fallback chain.

## Changes
- Added complete preflight checks for the automatic source-folder supervision manifest before model construction/training: expected schema, 41 canonical classes in order, non-empty mappings, group references, unique in-range class indices, and optional class-name/mask consistency.
- Fixed annotation overview rendering for regular image inputs as well as GeoTIFF inputs.
- Added local API Host-header and Origin checks to reduce DNS-rebinding/CSRF exposure for the loopback-only desktop service, plus baseline security response headers.
- Corrected outdated launcher and training regression tests; added tests for invalid manifest preflight, protected training parameters, image previews, Host-header rejection, cross-origin write rejection and response headers.
- Added CI matrix for Python 3.10/3.12 on Linux and Python 3.10 on Windows, including compilation, `pip check`, full tests, and a separate job using the pinned YOLO26-OBB training extra.
- Synchronized active release metadata to 2.1.10.11 and removed duplicate `.gitignore` entries.

## Compatibility and product invariants
- Existing UI and application architecture retained.
- Canonical 41-class taxonomy, class indices, training supervision semantics and all existing inference modes retained.
- Production inference does not ask users to select classes or assign per-image supervision masks.
- Option 2 continues to use raw-image detections as primary and orthomosaic detections only as gap-fill.
- Camera-position metadata remains a search hint; relative reconstruction is not treated as an absolute geographic anchor.

## Validation boundary
Local suite: 100 passed, 3 skipped. The three YOLO26 runtime tests are skipped because `ultralytics==8.4.231` is not installed in this environment. Python compilation passed. Rasterio emitted two expected `NotGeoreferencedWarning` warnings from a synthetic test fixture.

A global `pip check` in the build environment reports an unrelated pre-existing dependency conflict: installed `moviepy 2.2.1` requires Pillow `<12`, while the shared environment has Pillow `12.3.0`. MoviePy is not a dependency of this project; CI uses an isolated environment.

Not certified in this environment: Windows clean-install/GUI, CUDA model forward/backward, ONNX export parity, real LightGlue/ALIKED/PyCOLMAP execution, vendor-specific DJI/FLIR/Sentera temperature decoding, backup/restore acceptance, and real-flight/site positional or detection accuracy.
