"""Disk-space checks for large generated SolarPV artifacts."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil


@dataclass(frozen=True)
class DiskSpaceReport:
    """Encapsulates disk space report state and operations."""
    path: str
    free_bytes: int
    required_bytes: int
    reserve_bytes: int

    @property
    def available(self) -> bool:
        """Execute available on ``DiskSpaceReport``."""
        return self.free_bytes >= self.required_bytes + self.reserve_bytes


class InsufficientDiskSpace(OSError):
    """Raised before starting an artifact build that cannot fit safely."""


def check_disk_space(path: str | Path, *, required_bytes: int = 0,
                     reserve_bytes: int = 0) -> DiskSpaceReport:
    """Check free bytes on the filesystem containing ``path``.

    ``path`` may not exist yet; the nearest existing parent directory is used.
    No directories or files are created by this check.
    """
    required = int(required_bytes)
    reserve = int(reserve_bytes)
    if required < 0 or reserve < 0:
        raise ValueError("Disk-space requirements cannot be negative.")
    target = Path(path).expanduser().absolute()
    anchor = target
    while not anchor.exists() and anchor != anchor.parent:
        anchor = anchor.parent
    if not anchor.exists() or not anchor.is_dir():
        raise OSError(f"Cannot inspect free space for a directory: {path}")
    usage = shutil.disk_usage(anchor)
    return DiskSpaceReport(str(anchor), int(usage.free), required, reserve)


def require_disk_space(path: str | Path, *, required_bytes: int = 0,
                       reserve_bytes: int = 0, purpose: str = "operation") -> DiskSpaceReport:
    """Raise with a human-readable message unless required bytes plus reserve fit."""
    report = check_disk_space(path, required_bytes=required_bytes, reserve_bytes=reserve_bytes)
    if not report.available:
        needed = report.required_bytes + report.reserve_bytes
        raise InsufficientDiskSpace(
            f"Insufficient disk space for {purpose}: "
            f"{report.free_bytes / (1024 ** 3):.2f} GiB free, "
            f"{needed / (1024 ** 3):.2f} GiB required including safety reserve."
        )
    return report
