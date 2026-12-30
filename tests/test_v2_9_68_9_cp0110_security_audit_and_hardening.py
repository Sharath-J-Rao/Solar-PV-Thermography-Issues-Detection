"""Security audit regression guards for v2.9.68.9 (cp0110)."""
from __future__ import annotations

from pathlib import Path
import pytest

from thermoai.ai_provider import _validated_provider_base_url
from thermoai.auth import AuthError, authenticate_bearer_token, required_role_for_request


def test_hr110_jwt_rejects_alg_none_and_hmac_confusion_with_public_key(monkeypatch) -> None:
    monkeypatch.setenv("SOLARPV_JWT_PUBLIC_KEY", "-----BEGIN PUBLIC KEY-----\nFAKE\n-----END PUBLIC KEY-----")
    monkeypatch.delenv("SOLARPV_JWT_SECRET", raising=False)
    monkeypatch.delenv("SOLARPV_JWT_JWKS_URL", raising=False)

    monkeypatch.setenv("SOLARPV_JWT_ALGORITHMS", "RS256,none")
    with pytest.raises(AuthError) as exc_none:
        authenticate_bearer_token("a.b.c")
    assert exc_none.value.status_code == 401
    assert "none" in exc_none.value.detail.lower() or "pyjwt" in exc_none.value.detail.lower()

    monkeypatch.setenv("SOLARPV_JWT_ALGORITHMS", "HS256")
    with pytest.raises(AuthError) as exc_hs:
        authenticate_bearer_token("a.b.c")
    assert exc_hs.value.status_code == 401
    assert "incompatible" in exc_hs.value.detail.lower() or "pyjwt" in exc_hs.value.detail.lower()


def test_hr110_rbac_closes_sensitive_get_privilege_leaks() -> None:
    assert required_role_for_request("GET", "/api/v1/system/email") == "admin"
    assert required_role_for_request("GET", "/api/v1/system/endpoints") == "admin"

    for op_path in (
        "/api/v1/dataset/export-zip",
        "/api/v1/dataset/export-zip/task123",
        "/api/v1/train/export-zip",
        "/api/v1/train/log",
        "/api/v1/jobs/job123/log",
        "/api/v1/detect/live-log/download",
        "/api/v1/detect/job123/missed-diagnostics-log/download",
        "/api/v1/system/torch-status",
        "/api/v1/system/onnx-providers",
        "/api/v1/system/app-update/check",
        "/api/v1/system/run-alerts",
    ):
        assert required_role_for_request("GET", op_path) == "operator", f"Expected operator on GET {op_path}"


def test_hr110_ai_provider_blocks_cloud_metadata_ssrf_and_hardening_guards(monkeypatch) -> None:
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.7.192", 443))] if host == "api.openai.com" else [])
    for blocked in (
        "https://169.254.169.254/latest/meta-data",
        "https://metadata.google.internal/computeMetadata/v1",
        "https://100.100.100.200/latest/meta-data",
        "https://0.0.0.0/v1",
        "https://[fe80::1]/v1",
        "https://service.internal/v1",
    ):
        assert _validated_provider_base_url(blocked) is None, f"SSRF metadata URL must be rejected: {blocked}"

    assert _validated_provider_base_url("https://api.openai.com/v1") == "https://api.openai.com/v1"
    assert _validated_provider_base_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"

    root = Path(__file__).resolve().parents[1]
    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    assert 'SOLARPV_ENABLE_HOSTED_DOCS' in api_src
    assert 'SOLARPV_ALLOW_HOSTED_TEST_RUNNER' in api_src
    assert 'path.startswith("/api/v1/system/test-runner/")' in api_src
    assert 'path.startswith("/api/v1/system/mcp-data/")' in api_src
    assert '"dataset_parent"' in api_src[api_src.index("path_keys = {"):api_src.index("path_keys = {") + 400]

    vlm_src = (root / "thermoai/routes/vlm_training.py").read_text(encoding="utf-8")
    assert '".." not in workspace_name' in vlm_src
    assert '"X-Content-Type-Options": "nosniff"' in vlm_src

    ds_src = (root / "thermoai/routes/dataset_build.py").read_text(encoding="utf-8")
    assert "is_link_or_reparse_point(cand)" in ds_src

    qgis_src = (root / "thermoai/routes/qgis_plugin.py").read_text(encoding="utf-8")
    assert 'resolved.suffix.lower() not in {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp", ".webp"}' in qgis_src
    assert '"X-Content-Type-Options": "nosniff"' in qgis_src
