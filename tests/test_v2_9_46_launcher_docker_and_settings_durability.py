"""Regression tests for SolarPV v2.9.59 Cycle 7 launcher, Docker overlay, and SettingsStore durability."""
from __future__ import annotations

import os
from pathlib import Path


def test_settings_store_fsync_roundtrip_and_symlink_rejection(tmp_path: Path) -> None:
    from thermoai.settings import SettingsError, SettingsStore


    cfg_path = tmp_path / "user_settings.json"
    store = SettingsStore(cfg_path)
    updated = store.update({"DETECTION": {"Conf": 0.35, "NMS_IOU": 0.5}})
    assert updated["DETECTION"]["Conf"] == 0.35
    assert SettingsStore(cfg_path).get()["DETECTION"]["NMS_IOU"] == 0.5

    if hasattr(os, "symlink"):
        target = tmp_path / "real.json"
        target.write_text("{}", encoding="utf-8")
        link = tmp_path / "linked_settings.json"
        try:
            os.symlink(target, link)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            import pytest
            pytest.skip("Windows symlink privilege unavailable")
        linked_store = SettingsStore(link)
        try:
            linked_store.get()
            raise AssertionError("Expected SettingsError on symlinked settings read")
        except SettingsError:
            pass
        try:
            linked_store.update({"DETECTION": {"Conf": 0.4}})
            raise AssertionError("Expected SettingsError on symlinked settings write")
        except SettingsError:
            pass


def test_docker_overlays_and_launcher_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    iw_yml = (root / "docker-compose.inference-worker.yml").read_text(encoding="utf-8")
    assert "SOLARPV_DATA_ROOT: /data" in iw_yml
    assert "AWS_ACCESS_KEY_ID:" in iw_yml
    assert "GOOGLE_APPLICATION_CREDENTIALS:" in iw_yml

    dc_yml = (root / "docker-compose.yml").read_text(encoding="utf-8")
    dcm_yml = (root / "docker-compose.multi.yml").read_text(encoding="utf-8")
    env_ex = (root / ".env.example").read_text(encoding="utf-8")
    assert "SOLARPV_ENABLE_EXTERNAL_CLIENT_API" in dc_yml
    assert "SOLARPV_ENABLE_EXTERNAL_CLIENT_API" in dcm_yml
    assert "SOLARPV_ENABLE_EXTERNAL_CLIENT_API=1" in env_ex

    bat = (root / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert "Version('8.4.231')<=Version(ultralytics.__version__)<Version('8.5.0')" in bat
    assert "nvidia-smi" in bat
