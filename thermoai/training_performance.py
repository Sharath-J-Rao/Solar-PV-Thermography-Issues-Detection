"""Small, dependency-light helpers for resource-bounded training input pipelines."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path


_CGROUP_UNLIMITED_SENTINEL = 1 << 60


def _read_cgroup_available_memory(limit_path: str, usage_path: str, *, unlimited: str | None = None) -> int | None:
    """Read available bytes from a cgroup memory limit, when one is configured."""
    try:
        limit_text = Path(limit_path).read_text(encoding="ascii").strip()
        if unlimited is not None and limit_text == unlimited:
            return None
        limit = int(limit_text)
        usage = int(Path(usage_path).read_text(encoding="ascii").strip())
        if limit <= 0 or limit >= _CGROUP_UNLIMITED_SENTINEL:
            return None
        return max(0, limit - max(0, usage))
    except (OSError, ValueError):
        return None


def _cgroup_available_memory_bytes() -> int | None:
    """Prefer container memory headroom over host-wide memory statistics."""
    value = _read_cgroup_available_memory(
        "/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current", unlimited="max"
    )
    if value is not None:
        return value
    return _read_cgroup_available_memory(
        "/sys/fs/cgroup/memory/memory.limit_in_bytes",
        "/sys/fs/cgroup/memory/memory.usage_in_bytes",
    )


def _windows_available_memory_bytes() -> int | None:
    """Query GlobalMemoryStatusEx without depending on psutil on Windows."""
    if os.name != "nt":
        return None

    class _MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    try:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        windll = getattr(ctypes, "windll", None)
        if windll is not None and windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            avail_phys = int(status.ullAvailPhys)
            avail_page = int(status.ullAvailPageFile)
            return min(avail_phys, avail_page) if avail_page > 0 else avail_phys
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return None


def _posix_available_memory_bytes() -> int | None:
    """Read available physical pages on POSIX systems."""
    if os.name == "nt" or not hasattr(os, "sysconf"):
        return None
    try:
        pages = int(os.sysconf("SC_AVPHYS_PAGES"))
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        if pages >= 0 and page_size > 0:
            return pages * page_size
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return None


def available_host_memory_bytes() -> int | None:
    """Return available RAM, respecting cgroup limits and avoiding required extras."""
    cgroup_available = _cgroup_available_memory_bytes() if os.name != "nt" else None
    native_available = (
        _windows_available_memory_bytes() if os.name == "nt" else _posix_available_memory_bytes()
    )
    # Both the container limit and actual host headroom constrain allocations.
    available = [value for value in (cgroup_available, native_available) if value is not None]
    if available:
        return min(available)

    # Optional fallback for unusual platforms; psutil is not a required dependency.
    try:
        import psutil

        value = int(psutil.virtual_memory().available)
        return value if value >= 0 else None
    except Exception:
        return None


def resolve_dataloader_prefetch_factor(
    *,
    workers: int,
    batch_size: int,
    image_size: int | tuple[int, int] | list[int],
    available_memory_bytes: int | None,
    default_factor: int = 4,
    min_factor: int = 1,
    max_budget_bytes: int = 2 * 1024**3,
    fallback_budget_bytes: int = 512 * 1024**2,
) -> int | None:
    """Bound queued training batches by a conservative host-memory budget.

    PyTorch's prefetch factor is the number of batches prefetched per worker. The
    estimate counts two image-sized buffers per sample to leave room for decode /
    augmentation working memory. This is a guardrail, not an exact RSS predictor.
    """
    if isinstance(workers, bool) or isinstance(batch_size, bool):
        raise ValueError("workers and batch_size must be integers")
    workers = int(workers)
    batch_size = int(batch_size)
    if workers <= 0:
        return None
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    if isinstance(image_size, (tuple, list)):
        if len(image_size) != 2:
            raise ValueError("image_size must be an integer or (height, width)")
        height, width = (int(image_size[0]), int(image_size[1]))
    else:
        height = width = int(image_size)
    if height <= 0 or width <= 0:
        raise ValueError("image dimensions must be positive")
    if isinstance(default_factor, bool) or isinstance(min_factor, bool):
        raise ValueError("prefetch factor bounds must be integers")
    if default_factor < min_factor or min_factor < 1:
        raise ValueError("invalid prefetch factor bounds")

    if available_memory_bytes is not None:
        available = max(0, int(available_memory_bytes))
        budget = min(max_budget_bytes, max(16 * 1024**2, int(available * 0.10)))
        budget = min(budget, max(1, available))
    else:
        budget = int(fallback_budget_bytes)
    budget = max(1, budget)

    # uint8 RGB payload plus a second image-sized working buffer for transforms.
    per_batch_bytes = batch_size * height * width * 3 * 2
    per_factor_bytes = workers * per_batch_bytes
    factor = budget // max(1, per_factor_bytes)
    return max(min_factor, min(int(default_factor), int(factor)))


def configure_dataloader_prefetch(
    loader: object,
    *,
    image_size: int | tuple[int, int] | list[int],
    available_memory_bytes: int | None,
    shared_loader_count: int = 1,
) -> int | None:
    """Apply the memory-bounded prefetch factor before a DataLoader iterator exists."""
    if shared_loader_count < 1:
        raise ValueError("shared_loader_count must be positive")
    if getattr(loader, "iterator", None) is not None:
        raise RuntimeError("Cannot change prefetch after the persistent iterator has started.")
    workers_value = getattr(loader, "num_workers", 0)
    if isinstance(workers_value, bool):
        raise ValueError("DataLoader num_workers must be an integer")
    workers = int(workers_value or 0)
    if workers <= 0:
        return None
    batch_size_value = getattr(loader, "batch_size", None)
    if isinstance(batch_size_value, bool) or batch_size_value is None:
        raise ValueError("DataLoader batch_size must be a positive integer")
    factor = resolve_dataloader_prefetch_factor(
        workers=workers,
        batch_size=int(batch_size_value),
        image_size=image_size,
        available_memory_bytes=(None if available_memory_bytes is None else available_memory_bytes // shared_loader_count),
        max_budget_bytes=2 * 1024**3 // shared_loader_count,
        fallback_budget_bytes=512 * 1024**2 // shared_loader_count,
        default_factor=max(1, int(getattr(loader, "prefetch_factor", None) or 4)),
    )
    if factor is not None:
        # PyTorch consumes this value when its iterator is created. Ultralytics'
        # InfiniteDataLoader creates that iterator lazily on the first __iter__.
        setattr(loader, "prefetch_factor", factor)
    return factor
