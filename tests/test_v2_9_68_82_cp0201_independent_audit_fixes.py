"""Regression guards for Independent Code Audit F-01..F-07 and sibling defects SIM-01..SIM-02 (v2.9.68.82 / cp0201)."""
from __future__ import annotations

import builtins
import os
import socket
import symtable
import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

from thermoai import ai_provider, config, dataset_stat_cache, secret_store, settings, yoloe_pass2
from thermoai.connectors.registry import ConnectorRegistry
from thermoai.core import http_client


def test_f01_invalidate_dataset_stat_cache_evicts_across_multiple_instances(tmp_path: Path) -> None:
    ds_root = tmp_path / "ds_site"
    lbl_dir = ds_root / "labels"
    lbl_dir.mkdir(parents=True)
    lbl = lbl_dir / "tile_01.txt"
    lbl.write_text("1 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n", encoding="utf-8")

    home_a = tmp_path / "home_a"
    home_b = tmp_path / "home_b"
    cache_a = dataset_stat_cache.get_shared_dataset_stat_cache(home_a)
    cache_b = dataset_stat_cache.get_shared_dataset_stat_cache(home_b)
    assert cache_a.get_or_compute_label_counts(lbl) == {"1": 1}
    assert cache_b.get_or_compute_label_counts(lbl) == {"1": 1}

    removed = dataset_stat_cache.invalidate_dataset_stat_cache(ds_root)
    assert removed >= 2


def test_f02_and_sim02_strict_yolo_class_token_parsing(tmp_path: Path) -> None:
    lbl = tmp_path / "malformed.txt"
    lbl.write_text(
        "0 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n"
        "inf 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n"
        "-inf 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n"
        "nan 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n"
        "1.5 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n"
        "-1 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n"
        "999 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n"
        "2.0 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8\n",
        encoding="utf-8",
    )
    counts = dataset_stat_cache.parse_yolo_label_class_counts(lbl)
    assert counts == {"0": 1, "2": 1}
    assert dataset_stat_cache.parse_strict_yolo_class_id("inf") is None
    assert dataset_stat_cache.parse_strict_yolo_class_id("1.5") is None
    assert dataset_stat_cache.parse_strict_yolo_class_id("40", max_id=40) == 40
    assert dataset_stat_cache.parse_strict_yolo_class_id("41", max_id=40) is None


def test_f03_yoloe_gate_c_parity_between_memory_and_disk_paths(tmp_path: Path) -> None:
    # Build a flat uniform RGB tile (0 edge contrast -> Gate C MUST reject even when celsius_map=None)
    flat_tile = np.full((256, 256, 3), 120, dtype=np.uint8)
    sharp_tile = np.full((256, 256, 3), 40, dtype=np.uint8)
    sharp_tile[60:110, 60:120, :] = 230

    conn = yoloe_pass2.YOLOEPass2Connector(
        yoloe_pass2.YOLOEPass2Config(enabled=True, min_rectilinear_edge_contrast=10.0)
    )
    prop = {"class_name": "hotspot", "polygon": [[65.0, 65.0], [115.0, 65.0], [115.0, 105.0], [65.0, 105.0]]}
    assert conn._evaluate_tile_local_gate_c(prop, flat_tile, col_off=0, row_off=0) is False
    assert conn._evaluate_tile_local_gate_c(prop, sharp_tile, col_off=0, row_off=0) is True


def test_f06_distributed_disk_reference_canvas_preserves_dispersed_exemplars() -> None:
    img_w, img_h = 8192, 8192

    def _read_window(x0: int, y0: int, w: int, h: int):
        arr = np.full((h, w, 3), 50, dtype=np.uint8)
        return arr, np.ones((h, w), dtype=bool)

    # 3 exemplars thousands of pixels apart across an 8192x8192 site
    raw_bboxes = np.asarray(
        [
            [100.0, 100.0, 180.0, 160.0],
            [4000.0, 4100.0, 4090.0, 4170.0],
            [7800.0, 7900.0, 7920.0, 7990.0],
        ],
        dtype=np.float32,
    )
    raw_cls = np.asarray([0, 1, 2], dtype=np.int32)
    canvas, vprompts, retained, dropped = yoloe_pass2.YOLOEPass2Connector._build_distributed_disk_reference_canvas(
        _read_window,
        lambda a, _v: a,
        raw_bboxes,
        raw_cls,
        img_w=img_w,
        img_h=img_h,
        canvas_size=1024,
    )
    assert canvas.shape[0] <= 1024 and canvas.shape[1] <= 1024
    assert retained == 3 and dropped == 0
    assert len(vprompts["bboxes"]) == 3 and list(vprompts["cls"]) == [0, 1, 2]


def test_f04_cloud_vlm_mode_uses_cloud_fallback_model_not_local_ollama_tag(tmp_path: Path) -> None:
    st_store = settings.SettingsStore(tmp_path / "user_settings.json")
    ai_sec = secret_store.SecretStore(tmp_path / ".ai.enc", tmp_path / ".ai.key")
    vlm_sec = secret_store.SecretStore(tmp_path / ".vlm.enc", tmp_path / ".vlm.key")
    ai_sec.set("AIza-cloud-test-key-9999")
    st_store.update(
        {
            "AI_COPILOT": {"Provider": "gemini", "Model": "gemini-2.5-flash"},
            "VLM": {
                "BackendMode": "cloud",
                "Provider": "local",
                "Model": "qwen3-vl:8b-instruct",
                "BaseUrl": "http://127.0.0.1:11434/v1",
                "CloudFallbackProvider": "gemini",
                "CloudFallbackModel": "gemini-2.5-flash",
                "FallbackToCopilotKey": True,
            },
        }
    )

    def _fake_gai(host, port, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.78", int(port or 443)))]

    ai_provider.configure_fallback(st_store, ai_sec, vlm_sec)
    try:
        with patch.object(socket, "getaddrinfo", side_effect=_fake_gai):
            provs = ai_provider.configured_vlm_only_providers()
        assert len(provs) == 1
        assert provs[0].name == "gemini"
        assert provs[0].model == "gemini-2.5-flash"
        assert "qwen" not in provs[0].model.lower()
    finally:
        ai_provider.configure_fallback(None, None, None)


def test_f05_connector_sandbox_cooperative_cancel_and_inflight_saturation_cap() -> None:
    reg = ConnectorRegistry(failure_threshold=10, cooldown_seconds=10.0)
    cancelled_seen = threading.Event()
    gate = threading.Event()
    try:
        def _coop_slow(*, cancel_event: threading.Event):
            if cancel_event.wait(timeout=1.5):
                cancelled_seen.set()
            return "stopped"

        res = reg.invoke_sandboxed("coop_mod", _coop_slow, timeout_seconds=0.06)
        assert res.ok is False and "timed out" in str(res.error)
        assert cancelled_seen.wait(timeout=1.0), "cancel_event was not signalled on timeout"

        # Saturate timed-out in-flight cap and ensure new calls fail fast without spawning unbounded threads
        def _hung_cb():
            gate.wait(timeout=2.0)
            return "late"

        for idx in range(4):
            r_h = reg.invoke_sandboxed(f"hung_{idx}", _hung_cb, timeout_seconds=0.05)
            assert r_h.ok is False
        r_cap = reg.invoke_sandboxed("extra_mod", lambda: "ok", timeout_seconds=0.5)
        assert r_cap.ok is False and r_cap.circuit_open is True and "saturated" in str(r_cap.error)
    finally:
        gate.set()
        reg.close()


def test_f07_download_helper_does_not_leak_fd_or_temp_file_when_open_fails(tmp_path: Path) -> None:
    dest = tmp_path / "weights.bin"
    orig_open = os.open
    opened_fds: list[int] = []

    def _track_open(*a, **kw):
        fd = orig_open(*a, **kw)
        opened_fds.append(fd)
        return fd

    class _FailOpener:
        def open(self, *_a, **_kw):
            raise OSError("simulated network unreachable")

    with patch.object(http_client.urllib.request, "build_opener", return_value=_FailOpener()), patch.object(
        os, "open", side_effect=_track_open
    ):
        failed = False
        try:
            http_client.download_https_binary_atomic(
                "https://example.com/model.pt",
                dest,
                allowed_hosts=frozenset({"example.com"}),
                resolve_dns=False,
            )
        except OSError:
            failed = True
        assert failed is True
    assert opened_fds == [], f"Local temp fd should not be opened before network open succeeds: {opened_fds}"
    assert list(tmp_path.iterdir()) == []


def test_sim01_zero_undefined_module_globals_across_production_codebase() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    allowed_builtins = set(dir(builtins)) | {
        "__file__", "__name__", "__doc__", "__package__", "__spec__",
        "__annotations__", "__builtins__", "__loader__",
    }
    undef: list[tuple[str, str, str]] = []
    for pyf in sorted(repo_root.rglob("*.py")):
        rel = pyf.relative_to(repo_root).as_posix()
        if rel.startswith("tests/"):
            continue
        src = pyf.read_text(encoding="utf-8")
        st = symtable.symtable(src, rel, "exec")
        mod_defs = {s.get_name() for s in st.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}

        def _walk(tbl, scope_path: str) -> None:
            for sym in tbl.get_symbols():
                nm = sym.get_name()
                if sym.is_referenced() and sym.is_global() and not sym.is_assigned() and not sym.is_imported():
                    if nm not in mod_defs and nm not in allowed_builtins:
                        undef.append((rel, scope_path, nm))
            for ch in tbl.get_children():
                _walk(ch, f"{scope_path}.{ch.get_name()}")

        _walk(st, "<module>")
    assert undef == [], f"Undefined globals detected: {undef}"
