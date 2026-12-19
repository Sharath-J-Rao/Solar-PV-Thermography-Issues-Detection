"""Compare ONNX raw outputs on the installed CPU/CUDA/DirectML providers."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from thermoai.onnx_detector import ONNXDetector


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="Validated OBB .onnx model")
    parser.add_argument("--height", type=int, default=512)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--providers", nargs="+", default=["CPUExecutionProvider", "CUDAExecutionProvider", "DmlExecutionProvider"])
    parser.add_argument("--rtol", type=float, default=1e-3)
    parser.add_argument("--atol", type=float, default=1e-4)
    args = parser.parse_args()
    if args.height < 32 or args.width < 32:
        parser.error("--height and --width must be at least 32")
    detector = ONNXDetector(args.model, execution_provider="CPUExecutionProvider")
    detector.load()
    expected = detector.input_contract()["shape"]
    height = int(expected[2]) if isinstance(expected[2], int) and expected[2] > 0 else args.height
    width = int(expected[3]) if isinstance(expected[3], int) and expected[3] > 0 else args.width
    rng = np.random.default_rng(20261212)
    batch = rng.uniform(0.0, 1.0, size=(1, 3, height, width)).astype(np.float32)
    report = detector.validate_provider_parity(batch, args.providers, rtol=args.rtol, atol=args.atol)
    report["model"] = str(args.model.resolve())
    report["input_shape"] = list(batch.shape)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
