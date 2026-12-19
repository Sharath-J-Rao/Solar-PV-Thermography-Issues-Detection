from __future__ import annotations

import os

import pytest

from thermoai.settings import _effective_cpu_count, resolve_training_workers


def test_training_workers_respect_process_cpu_quota(monkeypatch):
    monkeypatch.setattr(os, "process_cpu_count", lambda: 2, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 64)
    assert _effective_cpu_count() == 2
    assert resolve_training_workers({"AutoWorkers": True, "Workers": 7}, 0) == 1


def test_training_workers_fall_back_to_affinity_when_process_count_unavailable(monkeypatch):
    monkeypatch.setattr(os, "process_cpu_count", lambda: None, raising=False)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: {0, 1, 2, 3, 4, 5}, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 64)
    assert _effective_cpu_count() == 6
    assert resolve_training_workers({"AutoWorkers": True, "Workers": 0}, "cuda") == 3


def test_training_worker_count_keeps_existing_platform_caps():
    settings = {"AutoWorkers": True, "Workers": 0}
    assert resolve_training_workers(settings, 0, cpu_count=32, platform_name="windows") == 4
    assert resolve_training_workers(settings, 0, cpu_count=32, platform_name="linux") == 8
    assert resolve_training_workers(settings, 0, cpu_count=1, platform_name="linux") == 1


def test_training_workers_preserve_manual_and_cpu_only_settings():
    manual = {"AutoWorkers": False, "Workers": 5}
    assert resolve_training_workers(manual, 0, cpu_count=32) == 5
    auto_cpu = {"AutoWorkers": True, "Workers": 3}
    assert resolve_training_workers(auto_cpu, "cpu", cpu_count=32) == 3


def test_training_workers_ignore_unsupported_cpu_quota_and_use_affinity(monkeypatch):
    def unsupported():
        raise NotImplementedError

    monkeypatch.setattr(os, "process_cpu_count", unsupported, raising=False)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: {0, 1, 2, 3}, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 64)
    assert _effective_cpu_count() == 4


def test_training_workers_recognize_explicit_cuda_index_strings():
    settings = {"AutoWorkers": True, "Workers": 0}
    assert resolve_training_workers(settings, "cuda:0", cpu_count=12, platform_name="linux") == 6
    assert resolve_training_workers(settings, "CUDA:1", cpu_count=12, platform_name="linux") == 6


def test_training_workers_apply_windows_cuda_worker_safety_cap():
    settings = {"AutoWorkers": True, "Workers": 0}
    assert resolve_training_workers(settings, "cuda:0", cpu_count=12, platform_name="windows") == 4


def test_training_worker_selector_does_not_treat_booleans_as_cuda_device_ids():
    settings = {"AutoWorkers": True, "Workers": 3}
    assert resolve_training_workers(settings, False, cpu_count=32) == 3
    assert resolve_training_workers(settings, True, cpu_count=32) == 3


def test_cuda_device_recognition_for_deterministic_warning():
    from thermoai.training_job_runner import _is_cuda_training_device

    assert _is_cuda_training_device(0, True)
    assert _is_cuda_training_device("cuda:1", True)
    assert _is_cuda_training_device("0,1", True)
    assert not _is_cuda_training_device("cpu", True)
    assert not _is_cuda_training_device(True, True)
    assert not _is_cuda_training_device(0, False)


def test_resume_checkpoint_deterministic_setting_is_read_without_following_symlink(tmp_path):
    from thermoai.training_job_runner import _checkpoint_deterministic_setting

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    args = run_dir / "args.yaml"
    args.write_text("deterministic: true\n", encoding="utf-8")
    assert _checkpoint_deterministic_setting(run_dir) is True
    args.write_text("deterministic: false\n", encoding="utf-8")
    assert _checkpoint_deterministic_setting(run_dir) is False
    args.unlink()
    outside = tmp_path / "outside.yaml"
    outside.write_text("deterministic: true\n", encoding="utf-8")
    try:
        args.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")
    assert _checkpoint_deterministic_setting(run_dir) is None


def test_cuda_device_index_reports_explicit_device_not_process_default():
    from thermoai.training_job_runner import _cuda_device_index

    assert _cuda_device_index("cuda:1", 0) == 1
    assert _cuda_device_index("1", 0) == 1
    assert _cuda_device_index("1,0", 0) == 1
    assert _cuda_device_index(2, 0) == 2
    assert _cuda_device_index("auto", 1) == 1
    assert _cuda_device_index(True, 1) == 1


def test_ram_aware_training_prefetch_is_bounded_for_large_batches():
    from thermoai.training_performance import resolve_dataloader_prefetch_factor

    # A 4-worker, batch-32 1024px loader is cut below the upstream default 4.
    factor = resolve_dataloader_prefetch_factor(
        workers=4, batch_size=32, image_size=1024, available_memory_bytes=8 * 1024**3,
    )
    assert 1 <= factor < 4


def test_ram_aware_training_prefetch_keeps_default_for_small_batches_and_high_memory():
    from thermoai.training_performance import resolve_dataloader_prefetch_factor

    factor = resolve_dataloader_prefetch_factor(
        workers=2, batch_size=8, image_size=(640, 640), available_memory_bytes=64 * 1024**3,
    )
    assert factor == 4


def test_ram_aware_training_prefetch_returns_none_without_workers():
    from thermoai.training_performance import resolve_dataloader_prefetch_factor

    assert resolve_dataloader_prefetch_factor(
        workers=0, batch_size=16, image_size=1024, available_memory_bytes=8 * 1024**3,
    ) is None


def test_training_prefetch_memory_probe_respects_cgroup_limit(tmp_path):
    from thermoai.training_performance import _read_cgroup_available_memory

    limit = tmp_path / "memory.max"
    usage = tmp_path / "memory.current"
    limit.write_text(str(8 * 1024**3), encoding="ascii")
    usage.write_text(str(3 * 1024**3), encoding="ascii")
    assert _read_cgroup_available_memory(str(limit), str(usage), unlimited="max") == 5 * 1024**3
    limit.write_text("max", encoding="ascii")
    assert _read_cgroup_available_memory(str(limit), str(usage), unlimited="max") is None


def test_training_prefetch_memory_budget_never_exceeds_known_available_ram():
    from thermoai.training_performance import resolve_dataloader_prefetch_factor

    # Even with very little reported headroom, the estimate never inflates its budget
    # above available memory (the worker queue still has PyTorch's one-batch minimum).
    factor = resolve_dataloader_prefetch_factor(
        workers=8, batch_size=16, image_size=[1024, 1024], available_memory_bytes=8 * 1024**2,
    )
    assert factor == 1


def test_training_prefetch_rejects_malformed_dimensions_and_boolean_factor_bounds():
    from thermoai.training_performance import resolve_dataloader_prefetch_factor

    with pytest.raises(ValueError):
        resolve_dataloader_prefetch_factor(
            workers=2, batch_size=4, image_size=[640], available_memory_bytes=2 * 1024**3,
        )
    with pytest.raises(ValueError):
        resolve_dataloader_prefetch_factor(
            workers=2, batch_size=4, image_size=640, available_memory_bytes=2 * 1024**3,
            default_factor=True,
        )


def test_configure_dataloader_prefetch_accepts_rectangular_ultralytics_imgsz():
    from types import SimpleNamespace
    from thermoai.training_performance import configure_dataloader_prefetch

    loader = SimpleNamespace(num_workers=4, batch_size=32, prefetch_factor=4)
    factor = configure_dataloader_prefetch(
        loader, image_size=[1024, 768], available_memory_bytes=8 * 1024**3,
    )
    assert factor == 1
    assert loader.prefetch_factor == 1


def test_configure_dataloader_prefetch_leaves_zero_worker_loader_unchanged():
    from types import SimpleNamespace
    from thermoai.training_performance import configure_dataloader_prefetch

    loader = SimpleNamespace(num_workers=0, batch_size=16, prefetch_factor=None)
    assert configure_dataloader_prefetch(
        loader, image_size=640, available_memory_bytes=8 * 1024**3,
    ) is None
    assert loader.prefetch_factor is None
