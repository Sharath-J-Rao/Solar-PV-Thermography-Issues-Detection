"""Hosted JWT/OIDC-compatible authentication, RBAC, rate limiting, and audit logging."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

import hmac
import logging
import os
import re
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
        } or norm_path.startswith("/api/v1/system/mcp/") or norm_path.startswith("/api/v1/system/setup/"):
            return "admin"
        if (
            norm_path in {
                "/api/v1/hosted/files",
                "/api/v1/workspace/browse",
                "/api/v1/settings",
                "/api/v1/modules",
                "/api/v1/system/deployment-profiles",
                "/api/v1/system/integrations",
                "/api/v1/system/torch-status",
                "/api/v1/system/gpu-status",
                "/api/v1/system/onnx-providers",
                "/api/v1/system/app-update/check",
                "/api/v1/system/run-alerts",
                "/api/v1/events/stream",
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
        "/api/v1/system/maintenance/clear-cache",
        "/api/v1/system/app-update/apply",
        "/api/v1/system/startup",
        "/api/v1/system/install-torch",
        "/api/v1/train/vlm/install-deps",
    } or norm_path.startswith("/api/v1/modules/") or norm_path.startswith("/api/v1/system/email/") or norm_path.startswith("/api/v1/system/mcp/") or norm_path.startswith("/api/v1/system/docker-host") or norm_path.startswith("/api/v1/system/setup/"):
        return "admin"
    if (
        norm_path.endswith("/review")
        or norm_path.endswith("/bulk-review")
        or norm_path.endswith("/review-batch")
        or norm_path.endswith("/vlm-review")
        or norm_path.endswith("/exclude")
        or norm_path.endswith("/undo")
        or norm_path.endswith("/edit")
        or norm_path.endswith("/save-all")
        or norm_path.endswith("/reviewed-missed-issues")
        or norm_path.endswith("/import-missed-geojson")
        or norm_path.endswith("/clear-all")
        or norm_path.endswith("/reflectance-map")
        or norm_path in {"/api/v1/detect/open-manual-workspace", "/api/v1/detect/score-exported-geojson"}
        or norm_path.endswith("/project-single-issue")
        or norm_path.endswith("/check-issue-in-raw-images")
        or norm_path.endswith("/reconcile-previous-scan")
        or norm_path.endswith("/discover-missing-modules")
        or norm_path.endswith("/export-geojson")
        or norm_path.endswith("/export-kml")
        or norm_path.endswith("/refresh-image-zip")
        or "/vlm-patterns/" in norm_path
        or norm_path.startswith("/api/v1/train/ai/review/")
        or norm_path in {
            "/api/v1/vlm/chat",
            "/api/v1/vlm/scan-macro",
            "/api/v1/vlm/scan-micro",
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
    if (
        norm_path in {
            "/api/v1/browse",
            "/api/v1/dataset-index/scan",
            "/api/v1/detect",
            "/api/v1/detect/batch-folder-job",
            "/api/v1/detect/batch-folder-job/clear-queue",
            "/api/v1/detect/discover-batch-pairs",
            "/api/v1/detect/batch-feedback/reset",
            "/api/v1/detect/history/prune",
            "/api/v1/model/export-onnx",
            "/api/v1/plugin/detect",
            "/api/v1/plugin/upload",
            "/api/v1/projects",
            "/api/v1/settings",
            "/api/v1/storage/presign",
            "/api/v1/system/mcp-data/inventory",
            "/api/v1/system/mcp-data/read-file",
            "/api/v1/system/module-footprints/inspect",
            "/api/v1/system/onnx-parity",
            "/api/v1/train",
            "/api/v1/ui-state",
        }
        or norm_path.startswith("/api/v1/annotation/")
        or norm_path.startswith("/api/v1/dataset/")
        or norm_path.startswith("/api/v1/jobs/")
        or norm_path.startswith("/api/v1/labels/")
        or norm_path.startswith("/api/v1/models/")
        or norm_path.startswith("/api/v1/projects/")
        or norm_path.startswith("/api/v1/settings/preset/")
        or norm_path.startswith("/api/v1/train/")
        or norm_path.startswith("/api/v1/uploads/chunked")
        or (norm_path.startswith("/api/v1/detect/batch-folder-job/") and (norm_path.endswith("/cancel") or norm_path.endswith("/resume")))
        or (norm_path.startswith("/api/v1/detect/") and norm_path.endswith("/resume"))
        or (norm_path.startswith("/api/v1/detect/") and norm_path.endswith("/class-only-negative-feedback"))
        or (norm_path.startswith("/api/v1/detections/") and norm_path.endswith("/delete-all"))
    ):
        return "operator"
    # Fail closed: any new or unrecognized mutating route requires admin until explicitly classified.
    return "admin"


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


def extract_project_tenant(project: dict[str, Any] | None) -> str:
    """Return the normalized tenant owner ID of a project record (default ``"default"``)."""
    if not isinstance(project, dict):
        return "default"
    settings_doc = dict_or_empty(project.get("settings"))
    raw = project.get("tenant_id") if project.get("tenant_id") is not None else settings_doc.get("tenant_id")
    return str(raw or "default").strip() or "default"


def tenant_allows_project(principal: AuthenticatedPrincipal | None, project: dict[str, Any] | None) -> bool:
    """Return True when ``principal`` is authorized to access ``project`` under hosted tenant isolation."""
    if principal is None or project is None:
        return True
    p_tenant = str(getattr(principal, "tenant_id", "default") or "default").strip() or "default"
    proj_tenant = extract_project_tenant(project)
    return p_tenant == proj_tenant


def tenant_allows_storage_uri(
    principal: AuthenticatedPrincipal | None,
    location: Any,
    *,
    store: Any = None,
) -> tuple[bool, str | None]:
    """Enforce hosted tenant scoping on object-storage URIs while allowing jailed tenant-neutral local files."""
    if principal is None:
        return True, None
    p_tenant = str(getattr(principal, "tenant_id", "default") or "default").strip() or "default"
    if p_tenant == "default":
        return True, None
    raw_key = str(
        getattr(location, "key", None)
        or getattr(location, "raw_uri", "")
        or getattr(location, "raw", "")
        or ""
    ).strip().replace("\\", "/")
    norm_key = raw_key.lstrip("/")
    m_tenant = re.search(r"(?:^|/)tenants/([A-Za-z0-9._-]{1,128})(?:/|$)", norm_key)
    if m_tenant:
        if m_tenant.group(1) == p_tenant:
            return True, None
        return False, f"Storage object URI is outside tenant {p_tenant!r} boundary."
    m_proj = re.search(r"(?:^|/)projects/([A-Za-z0-9._-]{1,128})(?:/|$)", norm_key)
    if m_proj:
        if store is not None and hasattr(store, "get_project"):
            proj = store.get_project(m_proj.group(1))
            if proj is not None and tenant_allows_project(principal, proj):
                return True, None
        return False, f"Storage object URI is outside tenant {p_tenant!r} boundary."
    is_remote = bool(getattr(location, "is_remote", False)) or str(getattr(location, "scheme", "")).casefold() in {"s3", "gs"}
    if is_remote:
        return False, f"Storage object URI is outside tenant {p_tenant!r} boundary."
    if store is not None and hasattr(store, "connect") and hasattr(store, "get_project"):
        try:
            from contextlib import closing
            with closing(store.connect()) as conn:
                rows = conn.execute(
                    "SELECT DISTINCT project_id FROM assets WHERE LOWER(REPLACE(path,'\\','/')) LIKE ?",
                    (f"%/{norm_key.casefold()}" if "/" not in norm_key else f"%{norm_key.casefold()}",),
                ).fetchall()
            linked_pids = [str(r[0]) for r in rows if r and r[0]]
            if linked_pids:
                owned_any = False
                foreign_any = False
                for pid in linked_pids:
                    proj = store.get_project(pid)
                    if proj is not None:
                        if tenant_allows_project(principal, proj):
                            owned_any = True
                        else:
                            foreign_any = True
                if foreign_any and not owned_any:
                    return False, f"Storage object URI is outside tenant {p_tenant!r} boundary."
        except Exception:
            _AUTH_LOG.warning("Tenant storage ownership lookup failed; access denied.", exc_info=True)
            return False, "Could not verify tenant storage ownership."
    return True, None


def tenant_allows_upload_manifest(
    principal: AuthenticatedPrincipal | None,
    manifest: dict[str, Any] | None,
) -> tuple[bool, str | None]:
    """CHU-TENANT-01: Enforce hosted tenant ownership on chunked upload sessions."""
    if principal is None or not isinstance(manifest, dict):
        return True, None
    p_tenant = str(getattr(principal, "tenant_id", "default") or "default").strip() or "default"
    owner_tenant = str(manifest.get("tenant_id") or "default").strip() or "default"
    if owner_tenant == p_tenant:
        return True, None
    return False, f"Access denied: upload session belongs to a different tenant (caller tenant={p_tenant!r})."


def enforce_hosted_tenant_object_access(
    *,
    store: Any,
    principal: AuthenticatedPrincipal | None,
    path: str,
    query_params: Any = None,
    body_json: Any = None,
) -> tuple[bool, str | None]:
    """HR-AUD-09: Enforce object-level tenant ownership across project, job, run, detection, export, and RAG routes."""
    if principal is None or store is None:
        return True, None
    p_tenant = str(getattr(principal, "tenant_id", "default") or "default").strip() or "default"
    norm_path = str(path or "").rstrip("/")

    project_ids: set[str] = set()
    job_ids: set[str] = set()
    run_ids: set[str] = set()
    detection_ids: set[str] = set()

    _SKIP_PATH_TOKENS = {
        "active", "status", "history", "summary", "metrics", "live-metrics",
        "feedback", "batch", "batch-compare", "batch-folder-job", "batch-summary",
        "batch-feedback", "score-exported-geojson", "open-manual-workspace",
        "discover-batch-pairs", "live-log", "classes",
        "runs", "jobs", "vlm", "ai", "scheduler", "upload",
    }
    for pat, bucket in (
        (r"/api/v1/projects/([^/]+)", project_ids),
        (r"/api/v1/jobs/([^/]+)", job_ids),
        (r"/api/v1/detect/batch-folder-job/([^/]+)", job_ids),
        (r"/api/v1/detect/([^/]+)", job_ids),
        (r"/api/v1/dataset/jobs/([^/]+)", job_ids),
        (r"/api/v1/train/jobs/([^/]+)", job_ids),
        (r"/api/v1/plugin/jobs/([^/]+)", job_ids),
        (r"/api/v1/runs/([^/]+)", run_ids),
        (r"/api/v1/detections/([^/]+)", detection_ids),
        (r"/api/v1/plugin/detections/([^/]+)", detection_ids),
    ):
        m = re.search(pat, norm_path)
        if m:
            tok = m.group(1).strip()
            if tok and tok not in _SKIP_PATH_TOKENS:
                bucket.add(tok)

    def _add_key_value(k_raw: Any, v: Any, *, depth: int = 0) -> None:
        if depth > 8:
            return
        k = str(k_raw).strip().casefold()
        if isinstance(v, str):
            val = v.strip()
            if not val:
                return
            if k == "project_id":
                project_ids.add(val)
            elif k in {"job_id", "scope_job_id", "detect_job_id", "training_job_id", "batch_id"}:
                job_ids.add(val)
            elif k == "run_id":
                run_ids.add(val)
            elif k == "detection_id":
                detection_ids.add(val)
        elif isinstance(v, (list, tuple, set)):
            for item in v:
                if isinstance(item, str) and item.strip():
                    val = item.strip()
                    if k in {"project_ids", "project_id"}:
                        project_ids.add(val)
                    elif k in {"job_ids", "job_id", "batch_ids"}:
                        job_ids.add(val)
                    elif k in {"run_ids", "run_id"}:
                        run_ids.add(val)
                    elif k in {"detection_ids", "detection_id"}:
                        detection_ids.add(val)
                elif isinstance(item, (dict, list, tuple)):
                    _collect_any(item, depth=depth + 1)
        elif isinstance(v, dict):
            _collect_any(v, depth=depth + 1)

    def _collect_any(obj: Any, *, depth: int = 0) -> None:
        if depth > 8 or obj is None:
            return
        if isinstance(obj, dict):
            for k_raw, v in obj.items():
                if isinstance(v, dict):
                    _collect_any(v, depth=depth + 1)
                else:
                    _add_key_value(k_raw, v, depth=depth)
        elif isinstance(obj, (list, tuple)):
            for elem in obj:
                if isinstance(elem, tuple) and len(elem) == 2 and isinstance(elem[0], str):
                    _add_key_value(elem[0], elem[1], depth=depth)
                elif isinstance(elem, (dict, list, tuple)):
                    _collect_any(elem, depth=depth + 1)

    _collect_any(query_params)
    _collect_any(body_json)

    if hasattr(store, "get_job"):
        for jid in job_ids:
            try:
                job_row = store.get_job(jid)
            except Exception:
                job_row = None
            if isinstance(job_row, dict) and job_row.get("project_id"):
                project_ids.add(str(job_row["project_id"]))

    if hasattr(store, "get_run"):
        for rid in run_ids:
            try:
                run_row = store.get_run(rid)
            except Exception:
                run_row = None
            if isinstance(run_row, dict) and run_row.get("project_id"):
                project_ids.add(str(run_row["project_id"]))

    if hasattr(store, "get_detection_project_id"):
        for did in detection_ids:
            try:
                dpid = store.get_detection_project_id(did)
            except Exception:
                dpid = None
            if dpid:
                project_ids.add(dpid)

    if hasattr(store, "get_project"):
        for pid in project_ids:
            try:
                proj = store.get_project(pid)
            except Exception:
                proj = None
            if proj is not None and not tenant_allows_project(principal, proj):
                return False, f"Access denied: project {pid!r} belongs to a different tenant (caller tenant={p_tenant!r})."

    return True, None
