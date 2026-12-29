"""Regression guard for cp0221: CHU-TENANT-01 hosted chunked-upload session tenant isolation."""
from __future__ import annotations

from pathlib import Path

from thermoai.auth import AuthenticatedPrincipal, tenant_allows_upload_manifest


def test_chu_tenant_01_chunked_upload_manifest_tenant_isolation_and_route_wiring() -> None:
    p_alpha = AuthenticatedPrincipal(subject="u-a", role="operator", tenant_id="tenant-alpha", auth_method="jwt")
    p_beta = AuthenticatedPrincipal(subject="u-b", role="operator", tenant_id="tenant-beta", auth_method="jwt")
    p_default = AuthenticatedPrincipal(subject="u-d", role="admin", tenant_id="default", auth_method="token")

    manifest_alpha = {"upload_id": "a" * 32, "tenant_id": "tenant-alpha"}
    manifest_legacy = {"upload_id": "b" * 32}

    # Same tenant allowed; cross-tenant denied with explicit reason
    assert tenant_allows_upload_manifest(p_alpha, manifest_alpha) == (True, None)
    ok_b, err_b = tenant_allows_upload_manifest(p_beta, manifest_alpha)
    assert ok_b is False and err_b is not None and "tenant-beta" in err_b

    # Legacy manifest (no tenant_id) defaults to "default": allowed for default & desktop (None), denied for tenant-alpha
    assert tenant_allows_upload_manifest(None, manifest_alpha) == (True, None)
    assert tenant_allows_upload_manifest(p_default, manifest_legacy) == (True, None)
    assert tenant_allows_upload_manifest(p_alpha, manifest_legacy)[0] is False

    # Verify chunked_uploads.py persists tenant_id on start_upload and enforces get_manifest(upload_id, request) on status/chunk/complete
    repo = Path(__file__).resolve().parents[1]
    cu_src = (repo / "thermoai/routes/chunked_uploads.py").read_text(encoding="utf-8")
    assert "from ..auth import tenant_allows_upload_manifest" in cu_src
    assert '"tenant_id": _owner_tenant,' in cu_src
    assert "tenant_allows_upload_manifest(_req_principal, data)" in cu_src
    assert cu_src.count("get_manifest(upload_id, request)") == 5
