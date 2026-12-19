from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient

from thermoai.api import create_app
from thermoai.auth import (
    AuthError,
    SlidingWindowRateLimiter,
    authenticate_bearer_token,
    required_role_for_request,
    role_allows,
)
from thermoai.object_storage import (
    GCSObjectStorage,
    LocalObjectStorage,
    ObjectStorageError,
    S3ObjectStorage,
    parse_object_uri,
)


def test_jwt_and_rbac_authentication(monkeypatch) -> None:
    secret = "super-secret-signing-key-at-least-32-bytes"
    monkeypatch.setenv("SOLARPV_JWT_SECRET", secret)
    now = int(time.time())
    token = jwt.encode(
        {"sub": "user-1", "role": "reviewer", "tenant_id": "site-a", "exp": now + 300},
        secret,
        algorithm="HS256",
    )
    principal = authenticate_bearer_token(token, static_token="static-token-0000000000000000000000000")
    assert principal.subject == "user-1"
    assert principal.role == "reviewer"
    assert principal.tenant_id == "site-a"
    assert principal.auth_method == "jwt"

    assert role_allows("admin", "operator")
    assert role_allows("reviewer", "viewer")
    assert not role_allows("viewer", "reviewer")
    assert required_role_for_request("GET", "/api/v1/projects") == "viewer"
    assert required_role_for_request("POST", "/api/v1/detections/d1/review") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detect") == "operator"
    assert required_role_for_request("POST", "/api/v1/backup/restore") == "admin"

    expired = jwt.encode({"sub": "user-1", "exp": now - 10}, secret, algorithm="HS256")
    with pytest.raises(AuthError, match="expired"):
        authenticate_bearer_token(expired)


def test_sliding_window_rate_limiter() -> None:
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    assert limiter.allow("k", now=10.0) == (True, 0)
    assert limiter.allow("k", now=20.0) == (True, 0)
    allowed, retry = limiter.allow("k", now=30.0)
    assert allowed is False and retry >= 1
    assert limiter.allow("k", now=71.0) == (True, 0)


def test_hosted_mode_enforces_jwt_rbac_and_rate_limit(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    secret = "hosted-jwt-secret-key-minimum-32-chars"
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(data_root))
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("SOLARPV_JWT_SECRET", secret)
    monkeypatch.setenv("SOLARPV_RATE_LIMIT_RPM", "3")

    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    viewer_token = jwt.encode(
        {"sub": "viewer-1", "role": "viewer", "exp": int(time.time()) + 300},
        secret,
        algorithm="HS256",
    )
    headers = {"Authorization": f"Bearer {viewer_token}"}
    assert client.get("/api/v1/projects", headers=headers).status_code == 200
    assert client.post("/api/v1/projects", json={"name": "Blocked"}, headers=headers).status_code == 403
    assert client.get("/api/v1/projects", headers=headers).status_code == 200
    assert client.get("/api/v1/projects", headers=headers).status_code == 429


def test_object_storage_uri_and_backends(tmp_path: Path) -> None:
    with pytest.raises(ObjectStorageError):
        parse_object_uri("s3://bucket/../escape.tif")
    with pytest.raises(ObjectStorageError):
        parse_object_uri("ftp://example.com/file.tif")

    s3_loc = parse_object_uri("s3://solar-bucket/site-1/ortho.tif")
    assert s3_loc.is_remote and s3_loc.bucket == "solar-bucket" and s3_loc.key == "site-1/ortho.tif"

    gs_loc = parse_object_uri("gs://solar-gcs/site-1/ortho.tif")
    assert gs_loc.is_remote and gs_loc.bucket == "solar-gcs" and gs_loc.key == "site-1/ortho.tif"

    local = LocalObjectStorage(tmp_path)
    src = tmp_path / "sample.txt"
    src.write_text("ok", encoding="utf-8")
    loc = parse_object_uri("sample.txt")
    assert local.exists(loc)
    assert local.head(loc)["size_bytes"] == 2
    downloaded = local.download_file(loc, tmp_path / "copy" / "sample.txt")
    assert downloaded.read_text(encoding="utf-8") == "ok"

    fake_s3 = SimpleNamespace(
        head_object=lambda Bucket, Key: {"ContentLength": 12, "ETag": '"abc"'},
        generate_presigned_url=lambda op, Params, ExpiresIn: f"https://s3.example/{Params['Bucket']}/{Params['Key']}",
    )
    s3 = S3ObjectStorage(client=fake_s3)
    assert s3.head(s3_loc)["size_bytes"] == 12
    assert "solar-bucket/site-1/ortho.tif" in s3.presign_url(s3_loc)

    fake_blob = SimpleNamespace(
        exists=lambda: True,
        reload=lambda: None,
        size=99,
        etag="etag-1",
        generate_signed_url=lambda **kw: "https://storage.googleapis.com/signed",
    )
    fake_gcs = SimpleNamespace(bucket=lambda _b: SimpleNamespace(blob=lambda _k: fake_blob))
    gcs = GCSObjectStorage(client=fake_gcs)
    assert gcs.head(gs_loc)["size_bytes"] == 99
    assert gcs.presign_url(gs_loc).startswith("https://")


def test_auth_me_and_storage_routes_in_hosted_mode(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    sample = data_root / "ortho.tif"
    sample.write_bytes(b"TIFF")
    secret = "hosted-jwt-secret-key-minimum-32-chars"
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(data_root))
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("SOLARPV_JWT_SECRET", secret)

    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)
    viewer_token = jwt.encode(
        {"sub": "alice", "role": "viewer", "tenant_id": "acme", "exp": int(time.time()) + 300},
        secret,
        algorithm="HS256",
    )
    operator_token = jwt.encode(
        {"sub": "bob", "role": "operator", "tenant_id": "acme", "exp": int(time.time()) + 300},
        secret,
        algorithm="HS256",
    )

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {viewer_token}"})
    assert me.status_code == 200
    assert me.json() == {"subject": "alice", "role": "viewer", "tenant_id": "acme", "auth_method": "jwt"}

    head_resp = client.post(
        "/api/v1/storage/head",
        json={"uri": "ortho.tif"},
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert head_resp.status_code == 200
    assert head_resp.json()["size_bytes"] == 4

    presign_denied = client.post(
        "/api/v1/storage/presign",
        json={"uri": "ortho.tif", "method": "GET"},
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert presign_denied.status_code == 403

    presign_ok = client.post(
        "/api/v1/storage/presign",
        json={"uri": "ortho.tif", "method": "GET"},
        headers={"Authorization": f"Bearer {operator_token}"},
    )
    assert presign_ok.status_code == 200
    assert presign_ok.json()["scheme"] == "local"
    assert presign_ok.json()["url"].startswith("file://")

