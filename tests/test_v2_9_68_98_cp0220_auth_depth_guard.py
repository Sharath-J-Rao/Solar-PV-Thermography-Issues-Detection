"""Regression guard for cp0220: BUG-220-01 monotonic recursion depth cap inside enforce_hosted_tenant_object_access."""
from __future__ import annotations

from pathlib import Path

from thermoai.auth import AuthenticatedPrincipal, enforce_hosted_tenant_object_access
from thermoai.store import SQLiteStore


def test_bug220_01_alternating_list_dict_nesting_respects_depth_cap(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "depth_cp0220.sqlite3")
    proj_a = store.create_project("Alpha")["id"]
    with store.connect() as conn, conn:
        conn.execute("UPDATE projects SET settings_json=? WHERE id=?", ('{"tenant_id":"tenant-alpha"}', proj_a))

    p_beta = AuthenticatedPrincipal(subject="u-b", role="operator", tenant_id="tenant-beta", auth_method="jwt")

    # Build a 1,200-level alternating list->dict payload that would trigger RecursionError when depth reset to 1.
    payload: dict[str, object] = {"project_id": proj_a}
    for _ in range(600):
        payload = {"items": [payload]}

    # Must return safely without raising RecursionError!
    ok, _reason = enforce_hosted_tenant_object_access(
        store=store,
        principal=p_beta,
        path="/api/v1/jobs/batch-summary",
        body_json=payload,
    )
    assert isinstance(ok, bool)

    # Shallow nested list->dict (within depth <= 8) MUST still deny cross-tenant access!
    shallow: dict[str, object] = {"project_id": proj_a}
    for _ in range(2):
        shallow = {"items": [shallow]}
    ok_s, reason_s = enforce_hosted_tenant_object_access(
        store=store,
        principal=p_beta,
        path="/api/v1/jobs/batch-summary",
        body_json=shallow,
    )
    assert ok_s is False and reason_s is not None
