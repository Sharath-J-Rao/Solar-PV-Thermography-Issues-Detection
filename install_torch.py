"""Install compatible PyTorch and TorchVision wheels from the same hardware channel."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import json
from pathlib import Path

TORCH_VERSION = "2.14.1"
VISION_VERSION = "0.29.1"
CUDA_INDEXES = ((13, 2, "cu132"), (13, 0, "cu130"), (12, 6, "cu126"))


def choose_index(nvidia_smi_output: str | None) -> tuple[str, str]:
    """Return (wheel channel, reason), preferring the newest wheel supported by driver."""
    if not nvidia_smi_output:
        return "cpu", "NVIDIA driver not detected; selecting CPU-only PyTorch."
    match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", nvidia_smi_output, re.IGNORECASE)
    if not match:
        return "cpu", "NVIDIA GPU detected but driver CUDA capability is unknown; selecting CPU-only PyTorch."
    driver = (int(match.group(1)), int(match.group(2)))
    for required, minor, channel in CUDA_INDEXES:
        if driver >= (required, minor):
            return channel, f"NVIDIA driver supports CUDA {driver[0]}.{driver[1]}; selecting PyTorch {TORCH_VERSION} {channel}."
    return "cpu", f"NVIDIA driver CUDA {driver[0]}.{driver[1]} is too old for supported PyTorch {TORCH_VERSION} CUDA wheels; selecting CPU-only PyTorch."


def detect_driver() -> str | None:
    try:
        result = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def install(channel: str, log_path: Path) -> int:
    index = "cpu" if channel == "cpu" else channel
    command = [
        sys.executable, "-m", "pip", "install", "--upgrade", "--force-reinstall", f"torch=={TORCH_VERSION}", f"torchvision=={VISION_VERSION}",
        "--index-url", f"https://download.pytorch.org/whl/{index}", "--disable-pip-version-check",
        "--no-input", "--progress-bar", "on", "--log", str(log_path),
    ]
    cache_dir = os.environ.get("PIP_CACHE_DIR", "").strip()
    if cache_dir:
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        command.extend(["--cache-dir", cache_dir])
    print(f"Installing the {channel.upper()} PyTorch wheel from the official PyTorch wheel index.")
    # Resolve shared dependencies from PyPI, not the hardware wheel index.
    dependencies = [sys.executable, "-m", "pip", "install", "filelock>=3.32.7,<4; python_version < '3.11'", "filelock>=4.3,<5; python_version >= '3.11'", "sympy>=1.13.3", "setuptools>=77.0.3", "fsspec>=0.8.5", "jinja2>=3.1.6", "networkx>=2.5.1", "typing-extensions>=4.10.0", "--index-url", "https://pypi.org/simple", "--no-input", "--log", str(log_path)]
    code = subprocess.run(dependencies, check=False).returncode
    return code or subprocess.run(command, check=False).returncode


def verify(channel: str) -> bool:
    # Probe in a fresh interpreter: a failed CUDA import or CPU fallback must
    # never reuse torch modules or native libraries loaded before reinstalling.
    probe = (
        "import json, torch, torchvision; device = " + repr("cpu" if channel == "cpu" else "cuda") + "; boxes = torch.tensor([[0.,0.,2.,2.]], device=device); scores = torch.tensor([0.9], device=device); assert torchvision.ops.nms(boxes, scores, 0.5).tolist() == [0]; print(json.dumps({'version': torch.__version__, "
        "'vision': torchvision.__version__, 'cuda': torch.version.cuda, 'available': torch.cuda.is_available()}))"
    )
    try:
        result = subprocess.run([sys.executable, "-c", probe], capture_output=True,
                                text=True, timeout=120, check=True)
        info = json.loads(result.stdout.strip().splitlines()[-1])
        version = info["version"].split("+", 1)[0]
        cuda = info["cuda"]
        available = info["available"]
        if not isinstance(available, bool) or (cuda is not None and not isinstance(cuda, str)):
            raise ValueError("Invalid PyTorch probe response")
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError, TypeError, AttributeError) as exc:
        print(f"PyTorch verification failed: {exc}", file=sys.stderr)
        return False
    print(f"PyTorch {info['version']}; CUDA runtime={info['cuda']}; CUDA available={info['available']}")
    if info.get("vision", "").split("+", 1)[0] != VISION_VERSION:
        print("TorchVision version mismatch.", file=sys.stderr)
        return False
    if version != TORCH_VERSION:
        print(f"Expected PyTorch {TORCH_VERSION}, found {version}.", file=sys.stderr)
        return False
    if channel == "cpu":
        return cuda is None and not available
    expected_cuda = {name: f'{major}.{minor}' for major, minor, name in CUDA_INDEXES}.get(channel)
    if expected_cuda is None or cuda != expected_cuda or not available:
        print("CUDA wheel does not match the requested channel or CUDA is unavailable.", file=sys.stderr)
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    output = detect_driver()
    channel, reason = choose_index(output)
    if output and channel == "cpu":
        print("NVIDIA GPU/driver probe output detected.")
    print(reason)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    # Reuse a working, correctly pinned wheel instead of reinstalling gigabytes.
    if verify(channel):
        print("Compatible PyTorch is already installed; skipping wheel installation.")
        return 0
    code = install(channel, args.log)
    if code and channel != "cpu":
        print("CUDA PyTorch installation failed; falling back to the CPU wheel so training remains available.", file=sys.stderr)
        channel = "cpu"
        code = install(channel, args.log)
    if code:
        return code
    if verify(channel):
        return 0
    if channel != "cpu":
        if install("cpu", args.log):
            return 1
        return 0 if verify("cpu") else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
