# Engineering audit — v2.1.10.14

## Implemented in this increment

- Optional Detect & Review module dimension capture before inference.
- Single module size and multiple named module-size sets, selected with a dedicated checkbox.
- Input validation in both browser and API layers.
- Dimension settings persist through job creation, stored run configuration, isolated worker request reload, result payloads and export metadata.
- GeoJSON, review JSON and review CSV preserve the module-size context.

## Geometry correctness boundary

The dimension profile is currently context metadata. It does **not** resize or reshape YOLO-predicted OBB polygons. A physical module length/height pair alone is insufficient to derive a pixel-to-module scale, particularly for unregistered raw frames, oblique imagery or an unknown module orientation. The application therefore retains measured model polygons in source pixels and uses the verified GeoTIFF affine transform for georeferenced mapping. Applying a forced module-sized rectangle would create false defect geometry. A future geometry-fitting step must use independently validated module-to-image calibration and a defined association between detections and module type.

## Existing feature compatibility

The UI and API additions do not alter the model head, loss function, class mask, optimizer construction, tiling, inference backend selection or model variant controls. All five model scales and all seven optimizer choices remain present in the existing source. The 41-class taxonomy is not modified.

## Outstanding production work

1. Complete database migration and persistence acceptance against copies of real prior-version databases, with record-count and foreign-key reconciliation.
2. Complete the application-wide duplication audit and consolidate only verified duplicate services.
3. Complete GUI end-to-end review-to-training workflows and check validation split leakage.
4. Validate real `.pt`/ONNX parity and CPU/CUDA behavior on production hardware.
5. Validate OpenCV → LightGlue → PyCOLMAP localization on representative flight datasets and control points.
6. Implement/validate DJI, FLIR and Sentera radiometric adapters against vendor reference outputs.
7. Complete Windows clean-machine installation, inference-only runtime, security and operational acceptance.
8. Make module dimensions compulsory in the final production workflow; only after confirming calibration requirements for any geometry adjustment.
9. External production-platform integration remains deferred until its API contract is available.

## Test policy

No tests were run or modified. This audit distinguishes source presence from runtime certification. Static checks are described in `VALIDATION_v2.1.10.14.md`.
