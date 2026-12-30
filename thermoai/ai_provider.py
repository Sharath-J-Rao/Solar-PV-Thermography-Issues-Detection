"""Provider selection, failover, local Ollama vision adaptation, and strict VLM/Co-Pilot separation."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty
import logging

from dataclasses import dataclass
import json
import os
import re
import threading
import time
from typing import Any
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit


class AIProviderError(RuntimeError):
    """No configured AI provider could complete a request."""


@dataclass(frozen=True)
class Provider:
    """Encapsulates provider state and operations."""
    name: str
    api_key: str
    model: str
    base_url: str


_DEFAULTS = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "anthropic": "https://api.anthropic.com/v1",
    "local": "http://127.0.0.1:11434/v1",
}


_BLOCKED_METADATA_HOSTS: frozenset[str] = frozenset({
    "169.254.169.254",
    "100.100.100.200",
    "metadata.google.internal",
    "metadata.goog",
    "metadata.azure.internal",
    "instance-data",
})

_BLOCKED_REBINDING_SUFFIXES: tuple[str, ...] = (
    ".internal",
    ".local",
    ".localhost",
    ".nip.io",
    ".xip.io",
    ".sslip.io",
    ".localtest.me",
)


def _is_restricted_non_loopback_ip(ip_obj: Any, *, allow_loopback: bool) -> bool:
    if ip_obj.is_loopback:
        return not allow_loopback
    if ip_obj.is_link_local or ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_reserved:
        return True
    if not allow_loopback and ip_obj.is_private:
        return True
    return False


def _validate_resolved_provider_host(host: str, *, allow_loopback: bool = False) -> None:
    """AUD-05: Resolve domain hostnames via socket.getaddrinfo() and block private/link-local/metadata IPs."""
    import ipaddress
    import socket

    clean = str(host or "").strip().casefold()
    if not clean or clean in _BLOCKED_METADATA_HOSTS or any(clean.endswith(sfx) for sfx in _BLOCKED_REBINDING_SUFFIXES):
        raise AIProviderError(f"Blocked restricted AI provider host: {clean}")
    if allow_loopback and clean in {"localhost", "127.0.0.1", "::1"}:
        return
    try:
        ip_lit = ipaddress.ip_address(clean)
        if _is_restricted_non_loopback_ip(ip_lit, allow_loopback=allow_loopback):
            raise AIProviderError(f"Blocked restricted AI provider IP: {clean}")
        return
    except ValueError:
        logging.getLogger(__name__).debug("Resolving DNS for AI provider domain host %s", clean)

    try:
        addr_infos = socket.getaddrinfo(clean, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise AIProviderError(f"Could not resolve AI provider host: {clean}") from exc
    for info in addr_infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/ai_provider.py:95", exc_info=True)
            continue
        if _is_restricted_non_loopback_ip(resolved_ip, allow_loopback=allow_loopback):
            raise AIProviderError(f"AI provider host {clean} resolved to a restricted network address.")


def _validated_provider_base_url(value: str, *, resolve_dns: bool = True) -> str | None:
    """Validate configured provider origins before attaching API credentials (blocks SSRF metadata & DNS-rebinding)."""
    import ipaddress
    raw = str(value or "").strip()
    if "\\" in raw or any(ord(char) < 33 for char in raw):
        return None
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").casefold()
    if not host or host in _BLOCKED_METADATA_HOSTS or any(host.endswith(sfx) for sfx in _BLOCKED_REBINDING_SUFFIXES):
        return None
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    is_ip_literal = False
    try:
        ip_obj = ipaddress.ip_address(host)
        is_ip_literal = True
        if ip_obj.is_loopback:
            loopback = True
        elif ip_obj.is_link_local or ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_reserved:
            return None
    except ValueError:
        logging.getLogger(__name__).debug("Provider host %s is a domain name, not an IP literal", host)
    if (parsed.scheme not in {"https", "http"} or parsed.username or parsed.password
            or parsed.query or parsed.fragment or (port is not None and not 1 <= port <= 65535)
            or (parsed.scheme == "http" and not loopback)):
        return None
    if resolve_dns and not is_ip_literal and not loopback:
        try:
            _validate_resolved_provider_host(host, allow_loopback=False)
        except AIProviderError:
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
    parsed = urlsplit(request.full_url)
    host = (parsed.hostname or "").casefold()
    allow_lb = host in {"localhost", "127.0.0.1", "::1"}
    _validate_resolved_provider_host(host, allow_loopback=allow_lb)
    opener = urllib.request.build_opener(_RejectProviderRedirectHandler())
    return opener.open(request, timeout=timeout)


_RATE_LOCK = threading.Lock()
_NEXT_ALLOWED: dict[str, float] = {}
_COOLDOWN_UNTIL: dict[str, float] = {}

_SETTINGS_STORE: Any = None
_SECRET_STORE: Any = None
_VLM_SECRET_STORE: Any = None


def configure_fallback(settings_store: Any = None, secret_store: Any = None, vlm_secret_store: Any = None) -> None:
    """Register the Settings UI's AI_COPILOT and VLM values as configuration sources."""
    global _SETTINGS_STORE, _SECRET_STORE, _VLM_SECRET_STORE
    _SETTINGS_STORE = settings_store
    _SECRET_STORE = secret_store
    _VLM_SECRET_STORE = vlm_secret_store


def _settings_fallback_with_url(section_name: str = "AI_COPILOT") -> tuple[str, str, str, str]:
    """Best-effort (provider, model, api_key, base_url) from the Settings UI."""
    if _SETTINGS_STORE is None:
        return "", "", "", ""
    try:
        section = _SETTINGS_STORE.get().get(section_name, {})
    except Exception:  # noqa: BLE001
        return "", "", "", ""
    provider = str(section.get("Provider", "")).strip().casefold()
    model = str(section.get("Model", "")).strip()
    base_url = str(section.get("BaseUrl", "")).strip()
    api_key = ""
    secret_store = _VLM_SECRET_STORE if section_name == "VLM" else _SECRET_STORE
    if secret_store is not None:
        try:
            api_key = (secret_store.get() or "").strip()
        except Exception:  # noqa: BLE001
            api_key = ""
    return provider, model, api_key, base_url


def _settings_fallback(section_name: str = "AI_COPILOT") -> tuple[str, str, str]:
    provider, model, api_key, _base_url = _settings_fallback_with_url(section_name)
    return provider, model, api_key


def _wait_for_provider_slot(name: str) -> None:
    """Honor HTTP 429 Retry-After cooldowns and optional SOLARPV_AI_MAX_RPM pacing (0 = unthrottled)."""
    raw = os.environ.get("SOLARPV_AI_MAX_RPM", "0").strip()
    try:
        rpm = min(600, max(0, int(raw)))
    except ValueError:
        rpm = 0
    interval = (60.0 / rpm) if rpm > 0 else 0.0
    while True:
        with _RATE_LOCK:
            now = time.monotonic()
            allowed = max(_NEXT_ALLOWED.get(name, 0.0) if interval > 0.0 else 0.0, _COOLDOWN_UNTIL.get(name, 0.0))
            if now >= allowed:
                if interval > 0.0:
                    _NEXT_ALLOWED[name] = now + interval
                return
            delay = allowed - now
        time.sleep(min(delay, 30.0))


def _set_provider_cooldown(name: str, seconds: float) -> None:
    with _RATE_LOCK:
        _COOLDOWN_UNTIL[name] = max(_COOLDOWN_UNTIL.get(name, 0.0), time.monotonic() + max(60.0, seconds))


def _is_loopback_url_string(url_text: str) -> bool:
    """Return True if url_text points to localhost / 127.0.0.1 / ::1."""
    if not url_text:
        return False
    import ipaddress
    s_host = (urlsplit(url_text).hostname or "").casefold()
    if s_host in {"localhost", "127.0.0.1", "::1"}:
        return True
    if s_host:
        try:
            return ipaddress.ip_address(s_host).is_loopback
        except ValueError:
            return False
    return False


def _resolve_vlm_cloud_key(cloud_provider: str, settings_key: str, vlm_sec: dict[str, Any]) -> str:
    """Resolve dedicated VLM cloud key or optional encrypted Copilot fallback key."""
    key = os.environ.get("SOLARPV_VLM_API_KEY", "").strip() or settings_key
    if not key:
        allow_fallback_key = (
            os.environ.get("SOLARPV_VLM_ALLOW_COPILOT_FALLBACK", "").strip() == "1"
            or bool(vlm_sec.get("FallbackToCopilotKey", False))
        )
        if allow_fallback_key and cloud_provider in {"gemini", "openai", "anthropic"}:
            _cp_prov, _cp_mod, cp_key = _settings_fallback("AI_COPILOT")
            if cp_key and (not _cp_prov or _cp_prov == cloud_provider):
                key = cp_key
    return key


def _vlm_providers() -> list[Provider]:
    """Return dedicated VLM provider(s) supporting local, cloud, and hybrid (Local Primary -> Cloud Fallback) modes."""
    settings_provider, settings_model, settings_key, settings_url = _settings_fallback_with_url("VLM")
    vlm_sec: dict[str, Any] = {}
    if _SETTINGS_STORE is not None:
        try:
            raw_sec = _SETTINGS_STORE.get().get("VLM")
            if isinstance(raw_sec, dict):
                vlm_sec = raw_sec
        except Exception:
            vlm_sec = {}
    backend_mode = (
        os.environ.get("SOLARPV_VLM_BACKEND_MODE", "").strip().casefold()
        or str(vlm_sec.get("BackendMode", "auto") or "auto").strip().casefold()
    )
    if backend_mode not in {"auto", "local", "cloud", "hybrid"}:
        backend_mode = "auto"

    env_primary = os.environ.get("SOLARPV_VLM_PROVIDER", "").strip().casefold()
    primary = env_primary or settings_provider or "openai"
    switched_local_to_cloud = False
    if backend_mode == "local" and not env_primary:
        primary = "local"
    elif backend_mode == "cloud" and not env_primary and primary == "local":
        primary = str(vlm_sec.get("CloudFallbackProvider", "gemini") or "gemini").strip().casefold()
        switched_local_to_cloud = True
    if primary not in _DEFAULTS:
        primary = "openai"

    env_model = os.environ.get("SOLARPV_VLM_MODEL", "").strip()
    cloud_fb_model = (
        os.environ.get("SOLARPV_VLM_CLOUD_FALLBACK_MODEL", "").strip()
        or str(vlm_sec.get("CloudFallbackModel", "") or "").strip()
    )
    # F-04 & SIM-06: Enforce strict provider/model contract across auto/local/cloud/hybrid modes.
    low_sm = settings_model.casefold()
    looks_like_local_tag = (":" in settings_model) or low_sm.startswith(("qwen", "llava", "llama", "ollama/"))
    looks_like_cloud_tag = low_sm.startswith(("gemini-", "gpt-", "claude-", "o1-", "o3-", "o4-"))
    if env_model:
        model = env_model
    elif backend_mode == "cloud" and (switched_local_to_cloud or (primary in {"gemini", "openai", "anthropic"} and looks_like_local_tag)):
        model = cloud_fb_model
    elif backend_mode == "local" and looks_like_cloud_tag:
        # Do not send a saved cloud-only model tag (e.g. gemini-2.5-flash) to local Ollama when forced to local mode.
        return []
    else:
        model = settings_model or (cloud_fb_model if backend_mode == "cloud" else "")
    if not model:
        return []

    env_url = os.environ.get("SOLARPV_VLM_BASE_URL", "").strip()
    effective_settings_url = settings_url
    if not env_url and effective_settings_url and primary in {"gemini", "openai", "anthropic"}:
        # VLM-01: Never let a sticky local Ollama loopback URL hijack cloud VLM providers (WinError 10061).
        if _is_loopback_url_string(effective_settings_url):
            effective_settings_url = ""
    elif not env_url and effective_settings_url and primary == "local":
        # SIM-06: Never let a sticky cloud vendor URL hijack local Ollama/vLLM in local mode.
        s_host_loc = (urlsplit(effective_settings_url).hostname or "").casefold()
        if s_host_loc in {"api.openai.com", "generativelanguage.googleapis.com", "api.anthropic.com"}:
            effective_settings_url = ""
    raw_url = env_url or effective_settings_url or _DEFAULTS[primary]
    base_url = _validated_provider_base_url(raw_url)
    if not base_url:
        return []

    providers_out: list[Provider] = []
    key = _resolve_vlm_cloud_key(primary, settings_key, vlm_sec)
    if not key:
        host = (urlsplit(base_url).hostname or "").casefold()
        if primary == "local" or host in {"localhost", "127.0.0.1", "::1"}:
            key = "local-no-key-required"
    if key:
        providers_out.append(Provider(primary, key, model, base_url))

    # HR-199-SET-02: In hybrid mode (Local Primary -> Cloud Fallback), append the configured cloud fallback provider.
    if backend_mode == "hybrid":
        fb_prov = (
            os.environ.get("SOLARPV_VLM_CLOUD_FALLBACK_PROVIDER", "").strip().casefold()
            or str(vlm_sec.get("CloudFallbackProvider", "gemini") or "gemini").strip().casefold()
        )
        fb_model = (
            os.environ.get("SOLARPV_VLM_CLOUD_FALLBACK_MODEL", "").strip()
            or str(vlm_sec.get("CloudFallbackModel", "gemini-2.5-flash") or "gemini-2.5-flash").strip()
        )
        if fb_prov in {"gemini", "openai", "anthropic"} and fb_model:
            fb_key = _resolve_vlm_cloud_key(fb_prov, settings_key, vlm_sec)
            fb_url = _validated_provider_base_url(_DEFAULTS[fb_prov])
            if fb_key and fb_url and not any(p.name == fb_prov and p.model == fb_model for p in providers_out):
                providers_out.append(Provider(fb_prov, fb_key, fb_model, fb_url))
    return providers_out


def configured_vlm_only_providers() -> list[Provider]:
    """Strictly return ONLY dedicated VLM providers (never falling back to AI Co-Pilot unless SOLARPV_VLM_ALLOW_COPILOT_FALLBACK=1)."""
    dedicated = _vlm_providers()
    if dedicated:
        return dedicated
    if os.environ.get("SOLARPV_VLM_ALLOW_COPILOT_FALLBACK", "").strip() == "1":
        return configured_providers(target="copilot")
    return []


def configured_providers(*, target: str = "copilot") -> list[Provider]:
    """Return configured providers for `copilot`, `vlm`, or `vlm_strict`."""
    norm_target = str(target or "copilot").strip().casefold()
    if norm_target in {"vlm", "vlm_strict"}:
        return configured_vlm_only_providers()
    settings_provider, settings_model, settings_key, settings_url = _settings_fallback_with_url("AI_COPILOT")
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
        base_url = os.environ.get(prefix + "_BASE_URL", "").strip()
        if name == primary:
            env_ai_url = os.environ.get("SOLARPV_AI_BASE_URL", "").strip()
            eff_set_url = settings_url
            if not env_ai_url and eff_set_url and name in {"gemini", "openai", "anthropic"} and _is_loopback_url_string(eff_set_url):
                eff_set_url = ""
            base_url = base_url or env_ai_url or eff_set_url
        validated_base_url = _validated_provider_base_url(base_url or _DEFAULTS[name])
        if not validated_base_url:
            continue
        base_url = validated_base_url
        if not key:
            host = (urlsplit(base_url).hostname or "").casefold()
            if name == "local" or host in {"localhost", "127.0.0.1", "::1"}:
                key = "local-no-key-required"
            else:
                continue
        if not model:
            continue
        providers.append(Provider(name, key, model, base_url))
    return providers


def provider_names(*, target: str = "copilot") -> list[str]:
    """Execute provider names."""
    return [provider.name for provider in configured_providers(target=target)]


def _extract_http_error_detail(exc: urllib.error.HTTPError) -> str:
    """Read and sanitize a short error message from a rejected provider HTTP response."""
    try:
        body_bytes = exc.read(4096)
    except Exception:
        return ""
    if not body_bytes:
        return ""
    text = body_bytes.decode("utf-8", errors="replace").strip()
    detail = ""
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("code") or "")
            elif isinstance(err, str):
                detail = err
            elif parsed.get("message"):
                detail = str(parsed.get("message"))
            elif parsed.get("detail"):
                detail = str(parsed.get("detail"))
    except Exception:
        detail = text
    detail = re.sub(r"\s+", " ", detail or text).strip()
    detail = re.sub(r"(sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,})", "[redacted]", detail)
    return detail[:220]


def _is_loopback_provider(provider: Provider) -> bool:
    host = (urlsplit(provider.base_url).hostname or "").casefold()
    return provider.name == "local" or host in {"localhost", "127.0.0.1", "::1"}


def _payload_has_images(payload: dict[str, Any]) -> bool:
    for msg in payload.get("messages", []) or []:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
    return False


def _request_ollama_native_chat(provider: Provider, payload: dict[str, Any], *, timeout: float = 90) -> dict[str, Any]:
    """Translate OpenAI-style multimodal messages to Ollama native `/api/chat` (`images: [base64]`)."""
    parsed = urlsplit(provider.base_url)
    base_path = parsed.path.rstrip("/")
    if base_path.endswith("/v1"):
        base_path = base_path[:-3]
    native_url = urlunsplit((parsed.scheme, parsed.netloc, base_path + "/api/chat", "", ""))

    ollama_messages: list[dict[str, Any]] = []
    for item in payload.get("messages", []) or []:
        role = str(item.get("role") or "user")
        content = item.get("content")
        if isinstance(content, list):
            texts: list[str] = []
            images_b64: list[str] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    texts.append(str(part.get("text") or ""))
                elif part.get("type") == "image_url":
                    raw_u = str((part.get("image_url") or {}).get("url") or "")
                    if ";base64," in raw_u:
                        images_b64.append(raw_u.split(";base64,", 1)[1])
            msg_obj: dict[str, Any] = {"role": role, "content": "\n".join(t for t in texts if t).strip()}
            if images_b64:
                msg_obj["images"] = images_b64
            ollama_messages.append(msg_obj)
        else:
            ollama_messages.append({"role": role, "content": str(content or "")})

    ollama_body: dict[str, Any] = {
        "model": provider.model,
        "messages": ollama_messages,
        "stream": False,
        "keep_alive": "15m",
        "options": {
            "temperature": float(payload.get("temperature", 0.1)),
            "num_predict": int(payload.get("max_tokens", 1400)),
        },
    }
    if isinstance(payload.get("response_format"), dict) and payload["response_format"].get("type") == "json_object":
        ollama_body["format"] = "json"
    headers = {"Content-Type": "application/json"}
    if provider.api_key and provider.api_key != "local-no-key-required":
        headers["Authorization"] = "Bearer " + provider.api_key
    req = urllib.request.Request(native_url, data=json.dumps(ollama_body).encode("utf-8"), headers=headers, method="POST")
    with _open_provider_request(req, timeout=timeout) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise AIProviderError("Local VLM response exceeded the response size limit.")
    doc = json.loads(raw.decode("utf-8"))
    msg = dict_or_empty(doc.get("message"))
    p_eval = int(doc.get("prompt_eval_count") or 0)
    c_eval = int(doc.get("eval_count") or 0)
    return {
        "model": doc.get("model"),
        "choices": [{
            "message": {
                "role": "assistant",
                "content": str(msg.get("content") or doc.get("response") or ""),
                "tool_calls": msg.get("tool_calls") or [],
            }
        }],
        "usage": {
            "prompt_tokens": p_eval,
            "completion_tokens": c_eval,
            "total_tokens": p_eval + c_eval,
        },
    }


def _post_raw_json(url: str, body: dict[str, Any], headers: dict[str, str], *, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    with _open_provider_request(request, timeout=timeout) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise AIProviderError("AI provider response exceeded the response size limit.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AIProviderError("AI provider returned an invalid response.") from exc


def _request_json(provider: Provider, payload: dict[str, Any], *, timeout: float = 90) -> dict[str, Any]:
    if provider.name == "anthropic":
        system = ""
        messages = []
        for item in payload.get("messages", []):
            role, content = item.get("role"), item.get("content")
            if role == "system":
                system = str(content)
            elif role in {"user", "assistant"}:
                if isinstance(content, list):
                    blocks: list[dict[str, Any]] = []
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
        headers = {"x-api-key": provider.api_key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
        return _post_raw_json(url, request_payload, headers, timeout=timeout)

    request_payload = {**payload, "model": provider.model}
    url = provider.base_url + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if provider.api_key and provider.api_key != "local-no-key-required":
        headers["Authorization"] = "Bearer " + provider.api_key
    elif not _is_loopback_provider(provider):
        headers["Authorization"] = "Bearer " + provider.api_key

    try:
        return _post_raw_json(url, request_payload, headers, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if _is_loopback_provider(provider) and exc.code in {400, 404, 422}:
            first_detail = _extract_http_error_detail(exc)
            if "tools" in request_payload or "tool_choice" in request_payload or "response_format" in request_payload:
                stripped = {k: v for k, v in request_payload.items() if k not in {"tools", "tool_choice", "response_format"}}
                try:
                    return _post_raw_json(url, stripped, headers, timeout=timeout)
                except urllib.error.HTTPError as exc2:
                    if exc2.code not in {400, 404, 422}:
                        raise
                    first_detail = _extract_http_error_detail(exc2) or first_detail
            if _payload_has_images(payload) or provider.base_url.endswith(":11434/v1"):
                try:
                    return _request_ollama_native_chat(provider, payload, timeout=timeout)
                except urllib.error.HTTPError as exc3:
                    native_detail = _extract_http_error_detail(exc3) or first_detail
                    raise AIProviderError(
                        f"{provider.name} ({provider.model}) rejected request (HTTP {exc3.code})"
                        + (f": {native_detail}" if native_detail else "")
                    ) from exc3
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 409", exc_info=True)
            raise AIProviderError(
                f"{provider.name} ({provider.model}) request rejected ({exc.code})"
                + (f": {first_detail}" if first_detail else "")
            ) from exc
        raise


def _extract_token_usage(result: dict[str, Any]) -> dict[str, int]:
    usage_raw = result.get("usage")
    raw_u = usage_raw if isinstance(usage_raw, dict) else {}
    p_tok = int(raw_u.get("prompt_tokens") or raw_u.get("input_tokens") or result.get("prompt_eval_count") or 0)
    c_tok = int(raw_u.get("completion_tokens") or raw_u.get("output_tokens") or result.get("eval_count") or 0)
    t_tok = int(raw_u.get("total_tokens") or (p_tok + c_tok))
    return {"prompt_tokens": max(0, p_tok), "completion_tokens": max(0, c_tok), "total_tokens": max(0, t_tok)}


def _normalize_response(provider: Provider, result: dict[str, Any]) -> dict[str, Any]:
    usage = _extract_token_usage(result if isinstance(result, dict) else {})
    if provider.name == "anthropic":
        content = result.get("content", [])
        text = "\n".join(str(item.get("text", "")) for item in content if item.get("type") == "text").strip()
        calls = [{"id": item.get("id", ""), "function": {"name": item.get("name", ""),
                  "arguments": json.dumps(item.get("input", {}), ensure_ascii=False)}}
                 for item in content if item.get("type") == "tool_use"]
        return {"content": text, "tool_calls": calls, "usage": usage}
    try:
        message = result["choices"][0]["message"]
        return {"content": message.get("content") or "", "tool_calls": message.get("tool_calls") or [], "usage": usage}
    except (KeyError, IndexError, TypeError) as exc:
        raise AIProviderError("AI provider returned an incomplete chat response.") from exc


def chat(messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None,
         max_tokens: int = 1200, temperature: float = 0.2, target: str = "copilot",
         timeout: float | None = None, model_override: str | None = None, local_only: bool = False,
         json_mode: bool = False) -> dict[str, Any]:
    """Call configured providers in order; fall back on quota or service failures."""
    norm_target = str(target or "copilot").strip().casefold()
    eff_timeout = float(timeout) if timeout is not None else (240.0 if norm_target in {"vlm", "vlm_strict"} else 90.0)
    providers = configured_providers(target=norm_target)
    if local_only:
        providers = [p for p in providers if urlsplit(p.base_url).hostname in {"localhost", "127.0.0.1", "::1"}]
    if model_override and str(model_override).strip() and providers:
        clean_ov = str(model_override).strip()
        providers = [Provider(p.name, p.api_key, clean_ov, p.base_url) for p in providers]
    if not providers:
        if norm_target in {"vlm", "vlm_strict"}:
            raise AIProviderError(
                "VLM Review is not configured yet. Open Settings → Vision-Language Model (VLM) and set your VLM provider & vision model (e.g. local 'qwen2.5vl:7b' or cloud 'gpt-4o' / 'gemini-2.5-flash')."
            )
        raise AIProviderError("Configure a provider key and model. Set SOLARPV_AI_PROVIDER and the matching API key/model variables.")
    payload: dict[str, Any] = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    failures: list[str] = []
    for provider in providers:
        try:
            _wait_for_provider_slot(provider.name)
            _t0 = time.monotonic()
            _raw_res = _request_json(provider, payload, timeout=eff_timeout)
            _lat_ms = int(round((time.monotonic() - _t0) * 1000.0))
            return {**_normalize_response(provider, _raw_res),
                    "provider": provider.name, "model": provider.model, "reported_model": _raw_res.get("model"),
                    "base_url": provider.base_url, "fallback": bool(failures), "latency_ms": _lat_ms}
        except urllib.error.HTTPError as exc:
            detail = _extract_http_error_detail(exc)
            suffix = f": {detail}" if detail else ""
            if exc.code == 429:
                try:
                    retry_after = float(exc.headers.get("Retry-After", "60"))
                except (TypeError, ValueError):
                    retry_after = 60.0
                _set_provider_cooldown(provider.name, retry_after)
                failures.append(provider.name + " quota reached (429)" + suffix)
                continue
            if exc.code >= 500:
                failures.append(provider.name + f" service unavailable ({exc.code})" + suffix)
                continue
            failures.append(provider.name + f" request rejected ({exc.code})" + suffix)
        except AIProviderError as exc:
            failures.append(str(exc))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failures.append(f"{provider.name} unavailable ({type(exc).__name__}: {exc})")
    raise AIProviderError("All configured AI providers failed: " + "; ".join(failures))


def test_connection(*, timeout: float = 15.0, target: str = "copilot") -> dict[str, Any]:
    """Run a lightweight round-trip check against the configured primary AI or VLM provider."""
    norm_target = str(target or "copilot").strip().casefold()
    if norm_target in {"vlm", "vlm_strict"}:
        providers = configured_vlm_only_providers()
        if not providers:
            raise AIProviderError(
                "Configure a dedicated VLM provider and model under Settings → Vision-Language Model (VLM) before testing VLM Review."
            )
        dedicated_vlm = True
    else:
        dedicated_vlm = False
        providers = configured_providers(target=norm_target)
        if not providers:
            raise AIProviderError("Configure an AI Co-Pilot provider, model, and API key before testing the connection.")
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
        detail = _extract_http_error_detail(exc)
        raise AIProviderError(f"{provider.name} rejected the connection test (HTTP {exc.code})" + (f": {detail}" if detail else ".")) from exc
    except (urllib.error.URLError, TimeoutError, OSError, AIProviderError) as exc:
        detail = str(exc).strip() or type(exc).__name__
        raise AIProviderError(f"{provider.name} connection test failed: {detail}") from exc
    latency_ms = int((time.monotonic() - started) * 1000)
    return {
        "ok": True,
        "target": norm_target,
        "source": "vlm" if dedicated_vlm else "copilot",
        "provider": provider.name,
        "model": provider.model,
        "latency_ms": latency_ms,
        "reply_preview": str(normalized.get("content") or "").strip()[:60],
    }
