from __future__ import annotations

import urllib.request

import pytest

from thermoai.ai_provider import _RejectProviderRedirectHandler, _validated_provider_base_url


@pytest.mark.parametrize("value, expected", [
    ("https://api.openai.com/v1", "https://api.openai.com/v1"),
    ("http://127.0.0.1:8080/v1", "http://127.0.0.1:8080/v1"),
    ("http://[::1]:8080/v1", "http://[::1]:8080/v1"),
])
def test_provider_base_url_accepts_https_and_loopback_http(value, expected, monkeypatch):
    import socket
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.7.192", 443))] if host == "api.openai.com" else [],
    )
    assert _validated_provider_base_url(value) == expected


@pytest.mark.parametrize("value", [
    "http://provider.example/v1",
    "https://user:password@provider.example/v1",
    "https://provider.example/v1?token=secret",
    "https://provider.example/v1#fragment",
    "https://provider.example/v1/../internal",
    "https://provider.example\\\\internal",
    "https://provider.example:99999/v1",
    "file:///etc/passwd",
])
def test_provider_base_url_rejects_unsafe_origins(value):
    assert _validated_provider_base_url(value) is None


def test_provider_redirect_handler_never_forwards_credentials_to_redirect_target():
    handler = _RejectProviderRedirectHandler()
    request = urllib.request.Request(
        "https://provider.example/v1/chat/completions",
        headers={"Authorization": "Bearer test-secret"}, method="POST",
    )
    redirected = handler.redirect_request(
        request, None, 302, "Found", {"Location": "https://attacker.example/collect"},
        "https://attacker.example/collect",
    )
    assert redirected is None
