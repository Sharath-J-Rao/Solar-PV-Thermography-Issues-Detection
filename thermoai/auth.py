"""Hosted JWT/OIDC-compatible authentication, RBAC, rate limiting, and audit logging."""
from __future__ import annotations

import hmac
import logging
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

_AUTH_LOG = logging.getLogger("thermoai.auth")
_JWKS_LOCK = threading.Lock()
_JWKS_CLIENTS: dict[str, Any] = {}

ROLE_LEVELS: dict[str, int] = {
    "viewer": 10,
    "reviewer": 20,
    "operator": 30,
    "admin": 40,
}


class AuthError(PermissionError):
    """Raised when bearer authentication or authorization fails."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = int(status_code)
        self.detail = detail


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Verified caller identity attached to hosted requests."""

    subject: str
    role: str = "admin"
    tenant_id: str = "default"
    auth_method: str = "static_token"
    claims: dict[str, Any] = field(default_factory=dict)


class SlidingWindowRateLimiter:
    """Bounded per-key sliding-window rate limiter for hosted endpoints."""

    def __init__(self, max_requests: int = 0, window_seconds: float = 60.0) -> None:
        self.max_requests = max(0, int(max_requests))
        self.window_seconds = max(1.0, float(window_seconds))
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, list[float]] = OrderedDict()

    def allow(self, key: str, *, now: float | None = None) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)`` using LRU eviction under flood."""
        if self.max_requests <= 0:
            return True, 0
        timestamp = time.monotonic() if now is None else float(now)
        cutoff = timestamp - self.window_seconds
        with self._lock:
            if len(self._buckets) >= 4096 and key not in self._buckets:
                stale_keys = [
                    k for k, stamps in self._buckets.items()
                    if not stamps or stamps[-1] <= cutoff
                ]
                for k in stale_keys:
                    self._buckets.pop(k, None)
                while len(self._buckets) >= 4096:
                    # Evict least-recently-used key (preserving active high-rate callers).
                    self._buckets.popitem(last=False)
            timestamps = [t for t in self._buckets.get(key, ()) if t > cutoff]
            if len(timestamps) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (timestamp - timestamps[0])) + 1)
                self._buckets[key] = timestamps
                self._buckets.move_to_end(key)
                return False, retry_after
            timestamps.append(timestamp)
            self._buckets[key] = timestamps
            self._buckets.move_to_end(key)
            return True, 0


def _normalize_role(raw_role: Any) -> str:
    if isinstance(raw_role, (list, tuple)):
        candidates = [str(item).strip().casefold() for item in raw_role if str(item).strip()]
        valid = [c for c in candidates if c in ROLE_LEVELS]
        if valid:
            return max(valid, key=lambda name: ROLE_LEVELS[name])
        return "viewer"
    text = str(raw_role or "").strip().casefold()
    return text if text in ROLE_LEVELS else "viewer"


def authenticate_bearer_token(
    token: str,
    *,
    static_token: str | None = None,
) -> AuthenticatedPrincipal:
    """Verify a bearer token against the static service token or configured JWT key."""
    supplied = str(token or "").strip()
    if not supplied:
        raise AuthError(401, "A valid bearer token is required.")

    if static_token and hmac.compare_digest(supplied, static_token):
        return AuthenticatedPrincipal(
            subject="service-token",
            role="admin",
            tenant_id="default",
            auth_method="static_token",
        )

    jwt_secret = os.environ.get("SOLARPV_JWT_SECRET", "").strip()
    jwt_public_key = os.environ.get("SOLARPV_JWT_PUBLIC_KEY", "").strip()
    jwt_jwks_url = os.environ.get("SOLARPV_JWT_JWKS_URL", "").strip()
    if not jwt_secret and not jwt_public_key and not jwt_jwks_url:
        raise AuthError(401, "A valid bearer token is required.")

    if jwt_jwks_url and not jwt_public_key:
        import urllib.parse as _urlparse
        parsed_jwks = _urlparse.urlsplit(jwt_jwks_url)
        jwks_host = (parsed_jwks.hostname or "").strip().casefold()
        allow_local_http = (
            os.environ.get("SOLARPV_ALLOW_INSECURE_LOCAL_JWKS", "").strip() == "1"
            and jwks_host in {"127.0.0.1", "localhost", "::1"}
        )
        if parsed_jwks.scheme.casefold() != "https" and not allow_local_http:
            raise AuthError(401, "SOLARPV_JWT_JWKS_URL must use https:// in hosted mode.")
        if jwks_host in {"169.254.169.254", "metadata.google.internal", "100.100.100.200"}:
            raise AuthError(401, "SOLARPV_JWT_JWKS_URL cannot target cloud metadata endpoints.")

    try:
        import jwt
    except ImportError as exc:
        raise AuthError(401, "JWT authentication is configured but PyJWT is unavailable.") from exc

    if jwt_jwks_url and not jwt_public_key:
        try:
            with _JWKS_LOCK:
                jwk_client = _JWKS_CLIENTS.get(jwt_jwks_url)
                if jwk_client is None:
                    try:
                        jwk_client = jwt.PyJWKClient(jwt_jwks_url, timeout=5)
                    except TypeError:
                        jwk_client = jwt.PyJWKClient(jwt_jwks_url)
                    _JWKS_CLIENTS[jwt_jwks_url] = jwk_client
                key = jwk_client.get_signing_key_from_jwt(supplied).key
        except AuthError:
            raise
        except Exception as exc:
            raise AuthError(401, f"Unable to resolve OIDC signing key: {type(exc).__name__}") from exc
        default_algs = "RS256,ES256"
        key_is_asymmetric = True
    elif jwt_public_key:
        key = jwt_public_key
        default_algs = "RS256,ES256"
        key_is_asymmetric = True
    else:
        key = jwt_secret
        default_algs = "HS256"
        key_is_asymmetric = False
    allowed_alg_pool = (
        {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256", "PS384", "PS512", "EdDSA"}
        if key_is_asymmetric
        else {"HS256", "HS384", "HS512"}
    )
    raw_algs = [a.strip() for a in os.environ.get("SOLARPV_JWT_ALGORITHMS", default_algs).split(",") if a.strip()]
    if any(a.casefold() == "none" for a in raw_algs):
        raise AuthError(401, "Unsigned JWT algorithm 'none' is prohibited.")
    algorithms = [a for a in raw_algs if a in allowed_alg_pool]
    if not algorithms:
        raise AuthError(401, "Configured SOLARPV_JWT_ALGORITHMS are incompatible with the active JWT key type.")
    issuer = os.environ.get("SOLARPV_JWT_ISSUER", "").strip() or None
    audience = os.environ.get("SOLARPV_JWT_AUDIENCE", "").strip() or None
    decode_kwargs: dict[str, Any] = {
        "algorithms": algorithms,
        "options": {"require": ["exp", "sub"]},
    }
    if issuer:
        decode_kwargs["issuer"] = issuer
    if audience:
        decode_kwargs["audience"] = audience
    else:
        decode_kwargs["options"]["verify_aud"] = False

    try:
        claims = jwt.decode(supplied, key, **decode_kwargs)
    except jwt.ExpiredSignatureError as exc:
        raise AuthError(401, "Bearer token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError(401, f"Invalid bearer token: {type(exc).__name__}") from exc

    subject = str(claims.get("sub") or "").strip()
    if not subject:
        raise AuthError(401, "Token is missing a subject claim.")
    role = _normalize_role(claims.get("role") or claims.get("roles"))
    raw_tenant_claim = claims.get("tenant_id") if claims.get("tenant_id") is not None else claims.get("org_id")
    tenant_id = str(raw_tenant_claim or "default").strip() or "default"
    allowed_tenants_raw = os.environ.get("SOLARPV_ALLOWED_TENANT_ID", "").strip()
    if allowed_tenants_raw:
        allowed_tenants = {item.strip() for item in allowed_tenants_raw.split(",") if item.strip()}
        supplied_tenant = str(raw_tenant_claim or "").strip()
        if not supplied_tenant or supplied_tenant not in allowed_tenants:
            raise AuthError(403, "Token tenant is not authorized for this HelioRise instance.")
    return AuthenticatedPrincipal(
        subject=subject[:128],
        role=role,
        tenant_id=tenant_id[:128],
        auth_method="jwt",
        claims=dict(claims),
    )


def required_role_for_request(method: str, path: str) -> str:
    """Return the minimum RBAC role required for a hosted API route."""
    norm_method = str(method or "GET").upper()
    norm_path = str(path or "").rstrip("/")
    if (
        norm_path in {"/api/v1/system/folder-map", "/api/v1/system/open-folder", "/api/v1/system/local-tunnel", "/api/v1/system/preflight"}
        or norm_path.startswith("/api/v1/system/local-tunnel/")
        or norm_path.startswith("/api/v1/system/test-runner/")
        or norm_path.startswith("/api/v1/tests/")
        or norm_path == "/api/v1/system/mcp/policy"
        or norm_path == "/api/v1/system/mcp-data/write-file"
        or norm_path == "/api/v1/system/mcp-data/delete-file"
        or norm_path.startswith("/api/v1/system/mcp-source/")
    ):
        return "admin"
    if norm_method in {"GET", "HEAD", "OPTIONS"}:
        if norm_path in {
            "/api/v1/backup",
            "/api/v1/support/bundle",
            "/api/v1/system/logs",
            "/api/v1/system/logs/download",
            "/api/v1/system/worker-logs",
            "/api/v1/system/worker-logs/download",
            "/api/v1/system/email",
            "/api/v1/system/email/config",
            "/api/v1/system/endpoints",
            "/api/v1/system/docker-host",
            "/api/v1/system/docker-host/logs",
            "/api/v1/system/folder-path",
            "/api/v1/system/maintenance/storage",
            "/api/v1/hosted/files",
        } or norm_path.startswith("/api/v1/system/mcp/") or norm_path.startswith("/api/v1/system/setup/"):
            return "admin"
        if (
            norm_path in {
                "/api/v1/settings",
                "/api/v1/system/integrations",
                "/api/v1/system/torch-status",
                "/api/v1/system/gpu-status",
                "/api/v1/system/onnx-providers",
                "/api/v1/system/app-update/check",
                "/api/v1/system/run-alerts",
                "/api/v1/model/export-onnx-zip",
                "/api/v1/vlm/export-sft-rag",
                "/api/v1/vlm/sft-packages",
                "/api/v1/vlm/sft-packages/download",
                "/api/v1/dataset/export-zip",
                "/api/v1/train/export-zip",
                "/api/v1/train/log",
                "/api/v1/detect/live-log/download",
            }
            or norm_path.startswith("/api/v1/train/vlm/")
            or norm_path.startswith("/api/v1/train/scheduler/")
            or norm_path.startswith("/api/v1/system/mcp-data/")
            or norm_path.startswith("/api/v1/dataset/export-zip/")
            or (norm_path.startswith("/api/v1/jobs/") and norm_path.endswith("/log"))
            or (norm_path.startswith("/api/v1/detect/") and norm_path.endswith("/missed-diagnostics-log/download"))
        ):
            return "operator"
        return "viewer"
    if norm_path == "/api/v1/storage/head":
        return "viewer"
    if norm_path in {
        "/api/v1/backup/restore",
        "/api/v1/settings/reset",
        "/api/v1/system/folder-path",
        "/api/v1/system/folder-map",
        "/api/v1/system/open-folder",
        "/api/v1/system/maintenance/cleanup",
        "/api/v1/system/maintenance/vacuum",
        "/api/v1/system/app-update/apply",
        "/api/v1/system/startup",
        "/api/v1/system/install-torch",
        "/api/v1/train/vlm/install-deps",
    } or norm_path.startswith("/api/v1/system/email/") or norm_path.startswith("/api/v1/system/mcp/") or norm_path.startswith("/api/v1/system/docker-host") or norm_path.startswith("/api/v1/system/setup/"):
        return "admin"
    if (
        norm_path.endswith("/review")
        or norm_path.endswith("/bulk-review")
        or norm_path.endswith("/vlm-review")
        or norm_path.endswith("/exclude")
        or norm_path.endswith("/undo")
        or norm_path.endswith("/edit")
        or norm_path.endswith("/save-all")
        or norm_path.endswith("/reviewed-missed-issues")
        or norm_path.endswith("/import-missed-geojson")
        or norm_path.endswith("/clear-all")
        or norm_path.endswith("/reflectance-map")
        or norm_path == "/api/v1/detect/open-manual-workspace"
        or norm_path.endswith("/project-single-issue")
        or norm_path.endswith("/check-issue-in-raw-images")
        or norm_path.endswith("/export-geojson")
        or norm_path.endswith("/export-kml")
        or norm_path.endswith("/refresh-image-zip")
        or "/vlm-patterns/" in norm_path
        or norm_path.startswith("/api/v1/train/ai/review/")
        or norm_path in {
            "/api/v1/vlm/chat",
            "/api/v1/vlm/compare",
            "/api/v1/vlm/test",
            "/api/v1/vlm/actions/execute",
            "/api/v1/vlm/actions/decline",
        }
        or norm_path.startswith("/api/v1/vlm/conversation")
        or norm_path.startswith("/api/v1/train/ai/conversation")
        or norm_path.startswith("/api/v1/vlm/attachments")
        or norm_path.startswith("/api/v1/vlm/rag/rules")
    ):
        return "reviewer"
    return "operator"


def role_allows(actual_role: str, required_role: str) -> bool:
    """Return True when ``actual_role`` satisfies ``required_role``."""
    return ROLE_LEVELS.get(actual_role, 0) >= ROLE_LEVELS.get(required_role, 999)


def record_auth_event(
    event: str,
    *,
    path: str,
    method: str,
    client_ip: str | None = None,
    subject: str | None = None,
    role: str | None = None,
    tenant_id: str | None = None,
    status_code: int = 200,
    reason: str | None = None,
) -> None:
    """Emit a structured security audit record without ever logging raw credentials."""
    _AUTH_LOG.info(
        "auth_event=%s method=%s path=%s status=%d ip=%s subject=%s role=%s tenant=%s reason=%s",
        event,
        method,
        path,
        int(status_code),
        client_ip or "unknown",
        subject or "-",
        role or "-",
        tenant_id or "-",
        reason or "-",
    )
