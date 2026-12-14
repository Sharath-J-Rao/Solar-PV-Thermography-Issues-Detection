"""Provider selection, failover and tool-call normalization for the SolarPV Co-Pilot."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit
from dataclasses import dataclass
from typing import Any


class AIProviderError(RuntimeError):
    """No configured AI provider could complete a request."""


@dataclass(frozen=True)
class Provider:
    name: str
    api_key: str
    model: str
    base_url: str


_DEFAULTS = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "anthropic": "https://api.anthropic.com/v1",
}


def _validated_provider_base_url(value: str) -> str | None:
    """Validate configured provider origins before attaching API credentials."""
    raw = str(value or "").strip()
    if "\\" in raw or any(ord(char) < 33 for char in raw):
        return None
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").casefold()
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    if (parsed.scheme not in {"https", "http"} or not host or parsed.username or parsed.password
            or parsed.query or parsed.fragment or (port is not None and not 1 <= port <= 65535)
            or (parsed.scheme == "http" and not loopback)):
        return None
    path = parsed.path.rstrip("/")
    if any(part in {".", ".."} for part in path.split("/")) or "\\" in path:
        return None
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


class _RejectProviderRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward provider API keys to redirect targets."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _open_provider_request(request: urllib.request.Request, *, timeout: float):
    opener = urllib.request.build_opener(_RejectProviderRedirectHandler())
    return opener.open(request, timeout=timeout)
_RATE_LOCK = threading.Lock()
_NEXT_ALLOWED: dict[str, float] = {}
_COOLDOWN_UNTIL: dict[str, float] = {}

# Optional fallback sources for the primary provider/model/key, wired up once at app
# startup (see api.py) via configure_fallback(). Left as None in any context -- tests,
# the standalone worker, scripts -- that never calls it, so configured_providers() just
# keeps behaving as pure-environment-variable-driven as before.
_SETTINGS_STORE: Any = None
_SECRET_STORE: Any = None
_VLM_SECRET_STORE: Any = None


def configure_fallback(settings_store: Any = None, secret_store: Any = None, vlm_secret_store: Any = None) -> None:
    """Register the Settings UI's AI_COPILOT and VLM values as fallback sources.

    When SOLARPV_AI_* / SOLARPV_VLM_* environment variables are not set,
    configured_providers() reads provider/model from ``settings_store`` and the
    API key from the corresponding encrypted SecretStore.
    """
    global _SETTINGS_STORE, _SECRET_STORE, _VLM_SECRET_STORE
    _SETTINGS_STORE = settings_store
    _SECRET_STORE = secret_store
    _VLM_SECRET_STORE = vlm_secret_store


def _settings_fallback(section_name: str = "AI_COPILOT") -> tuple[str, str, str]:
    """Best-effort (provider, model, api_key) from the Settings UI; empty strings on any failure."""
    if _SETTINGS_STORE is None:
        return "", "", ""
    try:
        section = _SETTINGS_STORE.get().get(section_name, {})
    except Exception:  # noqa: BLE001 - settings I/O must never break chat; fall back to env-only
        return "", "", ""
    provider = str(section.get("Provider", "")).strip().casefold()
    model = str(section.get("Model", "")).strip()
    api_key = ""
    secret_store = _VLM_SECRET_STORE if section_name == "VLM" else _SECRET_STORE
    if secret_store is not None:
        try:
            api_key = (secret_store.get() or "").strip()
        except Exception:  # noqa: BLE001 - a corrupt/undecryptable secret must not crash chat
            api_key = ""
    return provider, model, api_key


def _wait_for_provider_slot(name: str) -> None:
    """Serialize requests and pace each provider to a conservative default of 3 RPM."""
    raw = os.environ.get("SOLARPV_AI_MAX_RPM", "3").strip()
    try:
        rpm = min(60, max(1, int(raw)))
    except ValueError:
        rpm = 3
    interval = 60.0 / rpm
    while True:
        with _RATE_LOCK:
            now = time.monotonic()
            allowed = max(_NEXT_ALLOWED.get(name, 0.0), _COOLDOWN_UNTIL.get(name, 0.0))
            if now >= allowed:
                _NEXT_ALLOWED[name] = now + interval
                return
            delay = allowed - now
        time.sleep(min(delay, 30.0))


def _set_provider_cooldown(name: str, seconds: float) -> None:
    with _RATE_LOCK:
        _COOLDOWN_UNTIL[name] = max(_COOLDOWN_UNTIL.get(name, 0.0), time.monotonic() + max(60.0, seconds))


def _vlm_providers() -> list[Provider]:
    """Return dedicated VLM provider when configured via SOLARPV_VLM_* or Settings VLM."""
    settings_provider, settings_model, settings_key = _settings_fallback("VLM")
    env_primary = os.environ.get("SOLARPV_VLM_PROVIDER", "").strip().casefold()
    primary = env_primary or settings_provider or "openai"
    if primary not in _DEFAULTS:
        primary = "openai"
    key = os.environ.get("SOLARPV_VLM_API_KEY", "").strip() or settings_key
    model = os.environ.get("SOLARPV_VLM_MODEL", "").strip() or settings_model
    if not key or not model:
        return []
    base_url = _validated_provider_base_url(
        os.environ.get("SOLARPV_VLM_BASE_URL", "").strip() or _DEFAULTS[primary]
    )
    return [Provider(primary, key, model, base_url)] if base_url else []


def configured_providers(*, target: str = "copilot") -> list[Provider]:
    """Return the primary provider followed by configured fallbacks, with no API key in output.

    When ``target == "vlm"``, prefers dedicated VLM settings (``SOLARPV_VLM_*`` or
    Settings ``VLM``) and falls back to ``copilot`` providers only when no dedicated
    VLM provider/key/model is configured.
    """
    if str(target or "copilot").strip().casefold() == "vlm":
        dedicated = _vlm_providers()
        if dedicated:
            return dedicated
    settings_provider, settings_model, settings_key = _settings_fallback("AI_COPILOT")
    env_primary = os.environ.get("SOLARPV_AI_PROVIDER", "").strip().casefold()
    primary = env_primary or settings_provider or "openai"
    if primary not in _DEFAULTS:
        primary = "openai"
    requested = [primary]
    for name in os.environ.get("SOLARPV_AI_FALLBACK_PROVIDERS", "").split(","):
        name = name.strip().casefold()
        if name in _DEFAULTS and name not in requested:
            requested.append(name)
    providers: list[Provider] = []
    for name in requested:
        prefix = "SOLARPV_" + name.upper()
        key = os.environ.get(prefix + "_API_KEY", "").strip()
        if name == primary:
            key = key or os.environ.get("SOLARPV_AI_API_KEY", "").strip() or settings_key
        model = os.environ.get(prefix + "_MODEL", "").strip()
        if name == primary:
            model = model or os.environ.get("SOLARPV_AI_MODEL", "").strip() or settings_model
        if not key or not model:
            continue
        base_url = os.environ.get(prefix + "_BASE_URL", "").strip()
        if name == primary:
            base_url = base_url or os.environ.get("SOLARPV_AI_BASE_URL", "").strip()
        base_url = _validated_provider_base_url(base_url or _DEFAULTS[name])
        if not base_url:
            continue
        providers.append(Provider(name, key, model, base_url))
    return providers


def provider_names(*, target: str = "copilot") -> list[str]:
    return [provider.name for provider in configured_providers(target=target)]


def _request_json(provider: Provider, payload: dict[str, Any], *, timeout: float = 60) -> dict[str, Any]:
    if provider.name == "anthropic":
        system = ""
        messages = []
        for item in payload.get("messages", []):
            role, content = item.get("role"), item.get("content")
            if role == "system":
                system = str(content)
            elif role in {"user", "assistant"}:
                if isinstance(content, list):
                    blocks = []
                    for part in content:
                        if part.get("type") == "text":
                            blocks.append({"type": "text", "text": str(part.get("text", ""))})
                        elif part.get("type") == "image_url":
                            url = part.get("image_url", {}).get("url", "")
                            if isinstance(url, str) and url.startswith("data:") and ";base64," in url:
                                media, data = url[5:].split(";base64,", 1)
                                blocks.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": data}})
                    content = blocks
                messages.append({"role": role, "content": content})
        request_payload: dict[str, Any] = {
            "model": provider.model, "max_tokens": int(payload.get("max_tokens", 1200)),
            "messages": messages, "system": system,
        }
        if "tools" in payload:
            request_payload["tools"] = [{
                "name": item["function"]["name"],
                "description": item["function"].get("description", ""),
                "input_schema": item["function"]["parameters"],
            } for item in payload["tools"]]
        url = provider.base_url + "/messages"
        headers = {"x-api-key": provider.api_key, "anthropic-version": "2023-06-01"}
    else:
        request_payload = {**payload, "model": provider.model}
        url = provider.base_url + "/chat/completions"
        headers = {"Authorization": "Bearer " + provider.api_key}
    headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=json.dumps(request_payload).encode("utf-8"), headers=headers, method="POST")
    with _open_provider_request(request, timeout=timeout) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise AIProviderError("AI provider response exceeded the response size limit.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AIProviderError("AI provider returned an invalid response.") from exc


def _normalize_response(provider: Provider, result: dict[str, Any]) -> dict[str, Any]:
    if provider.name == "anthropic":
        content = result.get("content", [])
        text = "\n".join(str(item.get("text", "")) for item in content if item.get("type") == "text").strip()
        calls = [{"id": item.get("id", ""), "function": {"name": item.get("name", ""),
                  "arguments": json.dumps(item.get("input", {}), ensure_ascii=False)}}
                 for item in content if item.get("type") == "tool_use"]
        return {"content": text, "tool_calls": calls}
    try:
        message = result["choices"][0]["message"]
        return {"content": message.get("content") or "", "tool_calls": message.get("tool_calls") or []}
    except (KeyError, IndexError, TypeError) as exc:
        raise AIProviderError("AI provider returned an incomplete chat response.") from exc


def chat(messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None,
         max_tokens: int = 1200, temperature: float = 0.2, target: str = "copilot") -> dict[str, Any]:
    """Call configured providers in order; fall back on quota or service failures.

    SolarPV applies no request-frequency limiter. A provider's own quota still applies;
    fallback only works when another provider and its credentials are configured.
    """
    providers = configured_providers(target=target)
    if not providers:
        raise AIProviderError("Configure a provider key and model. Set SOLARPV_AI_PROVIDER and the matching API key/model variables.")
    payload: dict[str, Any] = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    failures: list[str] = []
    for provider in providers:
        try:
            _wait_for_provider_slot(provider.name)
            return {**_normalize_response(provider, _request_json(provider, payload)), "provider": provider.name,
                    "model": provider.model, "fallback": bool(failures)}
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                try:
                    retry_after = float(exc.headers.get("Retry-After", "60"))
                except (TypeError, ValueError):
                    retry_after = 60.0
                _set_provider_cooldown(provider.name, retry_after)
                failures.append(provider.name + " quota reached (429)")
                continue
            if exc.code >= 500:
                failures.append(provider.name + " service unavailable (" + str(exc.code) + ")")
                continue
            failures.append(provider.name + " request rejected (" + str(exc.code) + ")")
        except (urllib.error.URLError, TimeoutError, OSError, AIProviderError) as exc:
            failures.append(provider.name + " unavailable (" + type(exc).__name__ + ")")
    raise AIProviderError("All configured AI providers failed: " + "; ".join(failures))


def test_connection(*, timeout: float = 15.0, target: str = "copilot") -> dict[str, Any]:
    """Run a lightweight round-trip check against the configured primary AI or VLM provider."""
    norm_target = str(target or "copilot").strip().casefold()
    dedicated_vlm = norm_target == "vlm" and bool(_vlm_providers())
    providers = configured_providers(target=norm_target)
    if not providers:
        label = "VLM" if norm_target == "vlm" else "AI Co-Pilot"
        raise AIProviderError(f"Configure a {label} provider, model, and API key before testing the connection.")
    provider = providers[0]
    started = time.monotonic()
    payload: dict[str, Any] = {
        "messages": [{"role": "user", "content": "Reply with OK."}],
        "max_tokens": 16,
        "temperature": 0.0,
    }
    try:
        _wait_for_provider_slot(provider.name)
        normalized = _normalize_response(provider, _request_json(provider, payload, timeout=timeout))
    except urllib.error.HTTPError as exc:
        raise AIProviderError(f"{provider.name} rejected the connection test (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError, AIProviderError) as exc:
        detail = str(exc).strip() or type(exc).__name__
        raise AIProviderError(f"{provider.name} connection test failed: {detail}") from exc
    latency_ms = int((time.monotonic() - started) * 1000)
    return {
        "ok": True,
        "target": norm_target,
        "source": "vlm" if dedicated_vlm else ("copilot_fallback" if norm_target == "vlm" else "copilot"),
        "provider": provider.name,
        "model": provider.model,
        "latency_ms": latency_ms,
        "reply_preview": str(normalized.get("content") or "").strip()[:60],
    }
