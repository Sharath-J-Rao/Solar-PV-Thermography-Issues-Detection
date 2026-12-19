# Release notes — v2.1.10.31

## Included

- Configurable skip for orthomosaic tiles with less than 1% valid pixels by default; skipped tiles are reported independently from failed and processed tiles.
- ONNX low-level input tensor channel validation now follows model metadata; OBB image adapter remains explicitly 3-channel.
- Improved fixed end-to-end ONNX `max_det` validation using output tensor shape metadata.
- Added warning when ONNX embedded custom metadata cannot be read and sidecar fallback is used.
- Updated four regression test references/assertions and added a three-overlapping-tile regression case.
- Preserved `.29` and `.30` audit/regression corrections.

## Deferred / not claimed

- Full FastAPI-free inference worker runtime extraction.
- Trained 4+ channel/multimodal RGB/reflectance model support.
- PIX4Dmapper, PIX4Dmatic and Metashape calibrated photogrammetry projection.
- Windows/OneDrive acceptance, real CUDA/DirectML parity, and production site accuracy/performance qualification.

## Test restrictions

Test modules were edited but no tests were executed. Testing Data was not accessed or modified.
