# ONNX multispectral raster input (M-04)

This implementation retains the default three-channel thermal/RGB preprocessing. It does **not** modify the 41-class taxonomy, GIS masks, training loss, or existing model defaults, and does not introduce a global `ModalityProfile` (M-02 is excluded).

For a separately exported 4-, 5-, or 6-channel float32 ONNX OBB model, add a JSON sidecar at `<model.onnx>.metadata.json`. It must contain all existing taxonomy/task verification metadata required by the adapter, plus:

```json
{
  "input_bands": [1, 2, 3, 4, 5],
  "input_band_ranges": [[0, 1000], [0, 1000], [0, 1000], [0, 1000], [0, 1000]]
}
```

`input_bands` is the **one-based source GeoTIFF band order** expected by the trained model. `input_band_ranges` are five explicit per-band physical minimum/maximum values *after* reading GeoTIFF scale/offset metadata. Values are clipped to [0,1], invalid samples are zeroed, and the resulting tensor is float32 NCHW. No arbitrary duplication or conversion from RGB is applied. Missing/mismatched channels and missing/invalid model preprocessing metadata fail closed. Single-band/three-channel existing preprocessing is unchanged.

The model must really have a fixed ONNX input tensor channel dimension of 4–6, a compatible verified OBB output, and the configured canonical 41 classes. Existing 3-channel models continue to accept uint8 RGB/grayscale input through the previous path. Multiband models require real raster input; ordinary JPG/PNG frames cannot substitute for physically mapped bands.

**Limitations:** This is an inference-side mechanism for verified custom ONNX exports; it does not train a multispectral model, generate an ONNX model, choose band mappings, or certify multispectral accuracy. Validate camera band order, physical calibration, inference numerical parity and CUDA/DirectML provider support on target hardware and representative reflectance maps before commercial use.
