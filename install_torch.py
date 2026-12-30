"""Install compatible PyTorch and TorchVision wheels from the same hardware channel."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
from pathlib import Path

TORCH_VERSION = "2.14.1"
VISION_VERSION = "0.29.1"
CUDA_INDEXES = ((13, 2, "cu132"), (13, 0, "cu130"), (12, 8, "cu128"), (12, 6, "cu126"))
SUPPORTED_CHANNELS = ("auto", "cpu", "cu126", "cu128", "cu130", "cu132")


def choose_index(nvidia_smi_output: str | None) -> tuple[str, str]:
    """Return (wheel channel, reason), preferring the newest wheel supported by driver."""
    if not nvidia_smi_output:
        return "cpu", "NVIDIA driver not detected; CUDA installation unavailable."
    match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", nvidia_smi_output, re.IGNORECASE)
    if not match:
        return "cpu", "NVIDIA GPU detected but driver CUDA capability is unknown; CUDA installation unavailable."
    driver = (int(match.group(1)), int(match.group(2)))
    for required, minor, channel in CUDA_INDEXES:
        if driver >= (required, minor):
            return channel, f"NVIDIA driver supports CUDA {driver[0]}.{driver[1]}; selecting PyTorch {TORCH_VERSION} {channel}."
    return "cpu", f"NVIDIA driver CUDA {driver[0]}.{driver[1]} is too old for supported PyTorch {TORCH_VERSION} CUDA wheels; CUDA installation unavailable."


def _driver_api_version() -> str | None:
    # Query the installed CUDA driver when nvidia-smi omits its CUDA version.
    try:
        library = ctypes.WinDLL("nvcuda.dll") if os.name == "nt" else ctypes.CDLL("libcuda.so.1")
        version = ctypes.c_int()
        if library.cuInit(0) != 0 or library.cuDriverGetVersion(ctypes.byref(version)) != 0 or version.value <= 0:
            return None
        return f"CUDA Version: {version.value // 1000}.{(version.value % 1000) // 10}"
    except (OSError, AttributeError):
        return None


def detect_driver() -> str | None:
    try:
        result = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return _driver_api_version()
    if result.returncode == 0 and re.search(r'CUDA Version:\s*\d+\.\d+', result.stdout, re.IGNORECASE):
        return result.stdout
    return _driver_api_version()


def install(channel: str, log_path: Path, *, vision_only: bool = False, allow_cpu: bool = False) -> int:
    cuda_channels = {item[2] for item in CUDA_INDEXES}
    if channel == "cpu":
        if not allow_cpu:
            return 1
        index = "cpu"
        wheel_suffix = "+cpu"
    elif channel in cuda_channels:
        index = channel
        wheel_suffix = f"+{channel}"
    else:
        return 1
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "pip", "install", "--no-deps", "--force-reinstall",
        *([] if vision_only else [f"torch=={TORCH_VERSION}{wheel_suffix}"]),
        f"torchvision=={VISION_VERSION}{wheel_suffix}",
        "--index-url", f"https://download.pytorch.org/whl/{index}", "--disable-pip-version-check",
        "--no-input", "--progress-bar", "on", "--log", str(log_path),
    ]
    cache_dir = os.environ.get("PIP_CACHE_DIR", "").strip()
    if cache_dir:
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        command.extend(["--cache-dir", cache_dir])
    print(f"Installing the {channel.upper()} PyTorch wheel from the official PyTorch wheel index.")
    # Resolve shared dependencies from PyPI, not the hardware wheel index.
    dependencies = [
        sys.executable, "-m", "pip", "install",
        "filelock>=3.32.7,<4; python_version < '3.11'",
        "filelock>=4.3,<5; python_version >= '3.11'",
        "sympy>=1.13.3", "setuptools>=77.0.3", "fsspec>=0.8.5",
        "jinja2>=3.1.6", "networkx>=2.5.1", "typing-extensions>=4.10.0",
        "numpy<3", "Pillow",
        *(["--cache-dir", cache_dir] if cache_dir else []),
        "--index-url", "https://pypi.org/simple", "--no-input", "--log", str(log_path),
    ]
    raw_timeout = os.environ.get("SOLARPV_PIP_INSTALL_TIMEOUT_SECONDS", "3600").strip()
    try:
        pip_timeout = max(120, int(raw_timeout)) if raw_timeout else 3600
    except ValueError:
        pip_timeout = 3600
    try:
        code = subprocess.run(dependencies, check=False, timeout=pip_timeout).returncode
        return code or subprocess.run(command, check=False, timeout=pip_timeout).returncode
    except subprocess.TimeoutExpired as exc:
        print(f"PyTorch pip installation timed out after {pip_timeout}s: {exc}", file=sys.stderr)
        return 124


def verify(channel: str) -> bool:
    # Probe in a fresh interpreter: a failed CUDA import or CPU fallback must
    # never reuse torch modules or native libraries loaded before reinstalling.
    if channel not in SUPPORTED_CHANNELS:
        print(f"Unsupported verification channel: {channel}", file=sys.stderr)
        return False
    if channel == "auto":
        for _, _, cand in CUDA_INDEXES:
            if verify(cand):
                return True
        return False
    probe = (
        "import json, torch, torchvision; device = " + repr("cpu" if channel == "cpu" else "cuda")
        + "; boxes = torch.tensor([[0.,0.,2.,2.]], device=device); scores = torch.tensor([0.9], device=device);"
        + " assert torchvision.ops.nms(boxes, scores, 0.5).tolist() == [0]; print(json.dumps({'version': torch.__version__, "
        + "'vision': torchvision.__version__, 'cuda': torch.version.cuda, 'available': torch.cuda.is_available()}))"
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
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            print(str(exc.stderr)[-4000:], file=sys.stderr)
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
    expected_cuda = {name: f"{major}.{minor}" for major, minor, name in CUDA_INDEXES}.get(channel)
    if expected_cuda is None or cuda != expected_cuda or not available:
        print("CUDA wheel does not match the requested channel or CUDA is unavailable.", file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--channel", type=str.lower, choices=SUPPORTED_CHANNELS, default="auto")
    parser.add_argument("--verify", action="store_true", help="Verify existing PyTorch/TorchVision installation without installing.")
    args = parser.parse_args(argv)

    if args.verify:
        ok = verify(args.channel)
        if not ok:
            print(f"PyTorch verification did not pass for channel '{args.channel}'.", file=sys.stderr)
        return 0 if ok else 1

    if args.channel != "auto":
        if verify(args.channel):
            print(f"Compatible {args.channel.upper()} PyTorch and TorchVision already installed; no download.")
            return 0
        code = install(args.channel, args.log, allow_cpu=(args.channel == "cpu"))
        if code:
            return code
        return 0 if verify(args.channel) else 1

    # Auto mode: accept any already-working supported CUDA channel before driver discovery.
    for _, _, existing in CUDA_INDEXES:
        if verify(existing):
            print("Compatible CUDA PyTorch and TorchVision already installed; no download.")
            return 0
    args.log.parent.mkdir(parents=True, exist_ok=True)
    # Keep a healthy pinned CUDA torch wheel even if TorchVision is broken.
    probe = "import torch; assert torch.__version__.split('+')[0]==" + repr(TORCH_VERSION) + "; assert torch.cuda.is_available(); torch.ones(1,device='cuda').cpu(); print(torch.version.cuda)"
    try:
        result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=120, check=True)
        runtime = result.stdout.strip().splitlines()[-1]
        existing = next((name for major, minor, name in CUDA_INDEXES if runtime == f"{major}.{minor}"), None)
    except (OSError, subprocess.SubprocessError, IndexError):
        existing = None
    if existing:
        channel = existing
        code = install(channel, args.log, vision_only=True)
    else:
        channel, reason = choose_index(detect_driver())
        print(reason)
        if channel == "cpu":
            print("CUDA is required; CPU wheels will not be installed in auto CUDA mode.", file=sys.stderr)
            return 1
        code = install(channel, args.log)
    if code:
        return code
    return 0 if verify(channel) else 1


if __name__ == "__main__":
    raise SystemExit(main())
