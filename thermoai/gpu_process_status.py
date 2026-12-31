"""Read-only GPU process enumeration; never terminates any process."""
from __future__ import annotations

import json
import os
import ntpath
import re
import subprocess
import xml.etree.ElementTree as ET
from typing import Any


def parse_gpu_processes(report: str) -> list[dict[str, Any]]:
    """Parse NVIDIA XML, leaving unavailable WDDM memory values as null."""
    root = ET.fromstring(report)
    processes = []
    for index, gpu in enumerate(root.findall("gpu")):
        for proc in gpu.findall("./processes/process_info"):
            pid = (proc.findtext("pid") or "").strip()
            if not pid.isdigit():
                continue
            name = ntpath.basename((proc.findtext("process_name") or "").strip())
            memory = (proc.findtext("used_memory") or "").strip()
            match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*MiB", memory)
            processes.append({
                "gpu_index": index, "pid": int(pid), "process_name": name[:200],
                "type": (proc.findtext("type") or "").strip()[:32],
                "used_vram_mb": float(match.group(1)) if match else None,
            })
    return processes[:200]


def collect_windows_gpu_counters() -> list[dict[str, Any]]:
    """Read WDDM dedicated bytes and busy engines by PID; no command lines."""
    if os.name != "nt":
        return []
    script = r"""
$mem=@{}; $busy=@{}
Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -ErrorAction SilentlyContinue | ForEach-Object {
  if ($_.Name -match '^pid_(\d+)_') {
    $id=[int]$Matches[1]; $mem[$id]+=[double]$_.DedicatedUsage
  }
}
Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction SilentlyContinue | ForEach-Object {
  if ($_.Name -match '^pid_(\d+)_') {
    $id=[int]$Matches[1]; $busy[$id]=[Math]::Max([double]$busy[$id],[double]$_.UtilizationPercentage)
  }
}
$rows=@(foreach ($id in @($mem.Keys)+@($busy.Keys) | Sort-Object -Unique) {
  if ($mem[$id] -gt 1048576 -or $busy[$id] -gt 0) {
    $proc=Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($proc) { [pscustomobject]@{pid=$id;process_name=$proc.ProcessName;dedicated_vram_mb=[Math]::Round($mem[$id]/1MB,1);max_engine_utilization_pct=$busy[$id]} }
  }
})
ConvertTo-Json -InputObject @($rows | Sort-Object dedicated_vram_mb -Descending | Select-Object -First 30) -Compress
"""
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, text=True, timeout=8, check=False)
        rows = json.loads(result.stdout) if result.returncode == 0 else []
        return rows if isinstance(rows, list) else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def collect_gpu_processes() -> dict[str, Any]:
    """Query NVIDIA's own process table with a bounded timeout and no paths."""
    try:
        result = subprocess.run(["nvidia-smi", "-q", "-x"], capture_output=True,
                                text=True, timeout=8, check=False)
        if result.returncode != 0:
            return {"available": False, "processes": [], "reason": "NVIDIA process query failed"}
        return {"available": True, "processes": parse_gpu_processes(result.stdout),
                "windows_gpu_processes": collect_windows_gpu_counters(),
                "note": "Windows WDDM may omit per-process VRAM; null means unavailable."}
    except (OSError, subprocess.SubprocessError, ET.ParseError):
        return {"available": False, "processes": [], "reason": "NVIDIA process query unavailable"}
