"""Install one compatible PyTorch wheel: CUDA for a supported NVIDIA driver, CPU otherwise."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

TORCH_VERSION = "2.9.1"
CUDA_INDEXES = ((13, 0, "cu130"), (12, 8, "cu128"), (12, 6, "cu126"))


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
        sys.executable, "-m", "pip", "install", "--force-reinstall", f"torch=={TORCH_VERSION}",
        "--index-url", f"https://download.pytorch.org/whl/{index}", "--disable-pip-version-check",
        "--no-input", "--progress-bar", "on", "--log", str(log_path),
    ]
    cache_dir = os.environ.get("PIP_CACHE_DIR", "").strip()
    if cache_dir:
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        command.extend(["--cache-dir", cache_dir])
    print(f"Installing the {channel.upper()} PyTorch wheel from the official PyTorch wheel index.")
    return subprocess.run(command, check=False).returncode


def verify(channel: str) -> bool:
    try:
        import torch
    except Exception as exc:
        print(f"PyTorch import failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return False
    version = torch.__version__.split("+", 1)[0]
    print(f"PyTorch {torch.__version__}; CUDA runtime={torch.version.cuda}; CUDA available={torch.cuda.is_available()}")
    if version != TORCH_VERSION:
        print(f"Expected PyTorch {TORCH_VERSION}, found {version}.", file=sys.stderr)
        return False
    if channel != "cpu" and (torch.version.cuda is None or not torch.cuda.is_available()):
        print("CUDA wheel installed but CUDA is not usable; replacing it with the CPU wheel.", file=sys.stderr)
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
