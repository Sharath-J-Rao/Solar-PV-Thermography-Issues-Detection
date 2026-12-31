from thermoai import ai_provider
from thermoai.settings import SettingsStore
from thermoai.worker_runtime import create_inference_runtime


def test_headless_worker_has_persisted_local_vlm_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))
    for key in ("SOLARPV_VLM_PROVIDER", "SOLARPV_VLM_MODEL", "SOLARPV_VLM_BASE_URL", "SOLARPV_VLM_BACKEND_MODE"):
        monkeypatch.delenv(key, raising=False)
    settings = SettingsStore(tmp_path / "user_settings.json")
    settings.update({"VLM": {"Provider": "local", "Model": "qwen3-vl:8b-instruct", "BackendMode": "local"}})
    try:
        runtime = create_inference_runtime(tmp_path / "worker.sqlite")
        providers = ai_provider.configured_vlm_only_providers()
        assert providers and providers[0].model == "qwen3-vl:8b-instruct"
        assert runtime.state.settings is not None
    finally:
        ai_provider.configure_fallback()
