# Solar PV Thermography Detection App v2.1.10.14

## Two implementation sequences

1. **Module dimension input:** Detect & Review now offers an optional module-dimension section. One named length/height pair or up to 20 named dimension sets can be entered in millimetres. A dedicated checkbox enables multiple sets. The optional values are validated before inference starts and the UI remembers them.
2. **Persistence and export integration:** the configuration travels with the persisted inference request/run, completed result, each asset, GeoJSON feature metadata, and CSV/JSON review exports.

## Geometry handling

The detector's predicted OBB polygons are retained exactly in source-pixel coordinates. When source georeferencing is validated, the existing GeoTIFF affine transform determines geographic placement. Nominal module dimensions are not used to forcibly resize defect polygons because a separate, reliable pixel-to-module calibration is required to do that correctly.

## Compatibility

The 41-class taxonomy, YOLO26-OBB dual-head model, automatic folder-level supervision, augmentation compatibility, optimizer protections, five model sizes, seven optimizer choices, `.pt` training/inference, ONNX inference and all existing detection modes are retained.

## Validation note

No tests were run or modified. Static validation passed for 53 Python files, 5 JSON files and the embedded browser JavaScript. Windows/CUDA, model parity, radiometry and field accuracy remain unverified.
