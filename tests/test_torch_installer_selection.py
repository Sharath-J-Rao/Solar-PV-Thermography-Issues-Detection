from install_torch import choose_index


def test_no_nvidia_driver_selects_cpu():
    assert choose_index(None)[0] == "cpu"


def test_supported_nvidia_driver_selects_newest_compatible_cuda_channel():
    assert choose_index("NVIDIA-SMI 560.1 Driver Version: 560.1 CUDA Version: 12.6")[0] == "cu126"
    assert choose_index("Driver Version: 590.1 CUDA Version: 13.0")[0] == "cu130"


def test_old_or_unknown_nvidia_driver_falls_back_to_cpu():
    assert choose_index("Driver Version: 525.1 CUDA Version: 12.0")[0] == "cpu"
    assert choose_index("NVIDIA GPU found")[0] == "cpu"


def test_verify_rejects_incomplete_probe(monkeypatch):
    import subprocess
    import install_torch
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, '{"version":"2.14.1"}', ""))
    assert not install_torch.verify("cpu")
