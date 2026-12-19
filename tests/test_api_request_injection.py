"""Regression checks for lazily imported FastAPI Request annotations."""
from __future__ import annotations

from fastapi.testclient import TestClient

from thermoai.api import create_app


def test_factory_local_request_routes_receive_starlette_request(tmp_path):
    app = create_app(tmp_path / "request-injection.sqlite3")
    client = TestClient(app)

    integrations = client.get("/api/v1/system/integrations")
    assert integrations.status_code == 200, integrations.text
    assert "mcp" in integrations.json()

    attachment_bytes = b"thermal-image-upload-regression"
    uploaded = client.post(
        "/api/v1/train/ai/attachments",
        content=attachment_bytes,
        headers={
            "Content-Type": "application/octet-stream",
            "X-Filename": "thermal-frame.jpg",
        },
    )
    assert uploaded.status_code == 200, uploaded.text
    payload = uploaded.json()
    assert payload["size"] == len(attachment_bytes)
    assert payload["suffix"] == ".jpg"

    attachment_dir = tmp_path / "cache" / "ai_attachments"
    assert (attachment_dir / f"{payload['attachment_id']}.jpg").read_bytes() == attachment_bytes
    assert (attachment_dir / f"{payload['attachment_id']}.json").is_file()
