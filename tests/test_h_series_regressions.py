import os
import sys
from pathlib import Path

import pytest

from thermoai.onnx_detector import ONNXDetector
from thermoai.retention import cleanup_managed_artifacts
from thermoai.routes.chunked_uploads import build_router


@pytest.mark.skipif(os.name == "nt", reason="Linux cgroup paths require POSIX path semantics")
def test_nested_custom_cgroup_quota(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: set(range(16)), raising=False)
    files = {
        "/proc/self/cgroup": "0::/tenant/job",
        "/proc/self/mountinfo": "29 23 0:26 /tenant /custom rw - cgroup2 cgroup rw",
        "/custom/job/cpu.max": "max 100000",
        "/custom/cpu.max": "200000 100000",
    }

    def read(path, *args, **kwargs):
        if str(path) not in files:
            raise FileNotFoundError(str(path))
        return files[str(path)]

    monkeypatch.setattr(Path, "read_text", read)
    assert ONNXDetector._container_cpu_limit() == 2


def test_windows_cpu_defaults_unchanged(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert ONNXDetector._container_cpu_limit() is None


def test_upload_router_accepts_single_filesystem(tmp_path):
    router = build_router(tmp_path / "uploads")
    assert router.routes


def test_retention_does_not_follow_linked_cache_ancestor(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    external = tmp_path / "external"
    old = external / "datasets" / "virtual_merge_old"
    old.mkdir(parents=True)
    os.utime(old, (1, 1))
    try:
        (home / "cache").symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")

    class EmptyStore:
        def list_projects(self):
            return []

    report = cleanup_managed_artifacts(home, EmptyStore())
    assert old.is_dir()
    assert not report["virtual_merge_removed"]
