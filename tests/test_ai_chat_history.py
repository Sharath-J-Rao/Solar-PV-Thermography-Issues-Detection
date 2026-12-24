from __future__ import annotations

from contextlib import closing

from pathlib import Path
from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient

from thermoai.api import create_app
from thermoai.store import SCHEMA_VERSION, SQLiteStore


def test_ai_chat_history_is_bounded_and_survives_store_reopen(tmp_path: Path) -> None:
    database_path = tmp_path / "solar.sqlite3"
    conversation_id = str(uuid.uuid4())
    store = SQLiteStore(database_path)

    for index in range(105):
        store.append_ai_chat_message(conversation_id, "user" if index % 2 == 0 else "assistant", f"message-{index}")

    messages = store.get_ai_chat_messages(conversation_id, limit=100)
    assert len(messages) == 100
    assert messages[0]["content"] == "message-5"
    assert messages[-1]["content"] == "message-104"

    reopened = SQLiteStore(database_path)
    assert reopened.get_ai_chat_messages(conversation_id, limit=100) == messages
    with reopened.connect() as connection:
        assert connection.execute("SELECT MAX(id) FROM schema_migrations").fetchone()[0] == SCHEMA_VERSION
        assert connection.execute("SELECT 1 FROM schema_migrations WHERE id=12").fetchone() is not None


def test_ai_chat_history_expires_inactive_messages_on_restore(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "expiry.sqlite3")
    conversation_id = str(uuid.uuid4())
    old_timestamp = (datetime.now(timezone.utc) - timedelta(days=91)).isoformat()
    with store.transaction() as connection:
        connection.execute(
            "INSERT INTO ai_chat_messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
            (conversation_id, "user", "expired message", old_timestamp),
        )

    assert store.get_ai_chat_messages(conversation_id) == []
    with closing(store.connect()) as connection:
        assert connection.execute(
            "SELECT 1 FROM ai_chat_messages WHERE conversation_id=?", (conversation_id,)
        ).fetchone() is None


def test_ai_chat_api_restores_prior_turns_from_sqlite(tmp_path: Path, monkeypatch) -> None:
    import thermoai.ai_provider

    seen_requests: list[list[dict]] = []

    def fake_chat(messages, **kwargs):
        seen_requests.append(messages)
        return {"content": f"saved reply {len(seen_requests)}", "tool_calls": [], "provider": "test", "fallback": False}

    monkeypatch.setattr(thermoai.ai_provider, "chat", fake_chat)
    app = create_app(tmp_path / "api-chat.sqlite3")
    client = TestClient(app)
    conversation_id = str(uuid.uuid4())

    first = client.post("/api/v1/train/ai/chat", json={
        "conversation_id": conversation_id,
        "messages": [{"role": "user", "content": "What is the latest training job?"}],
    })
    assert first.status_code == 200
    assert first.json()["reply"] == "saved reply 1"

    restored = client.get(f"/api/v1/train/ai/conversation/{conversation_id}")
    assert restored.status_code == 200
    assert [item["content"] for item in restored.json()["messages"]] == [
        "What is the latest training job?", "saved reply 1",
    ]

    second = client.post("/api/v1/train/ai/chat", json={
        "conversation_id": conversation_id,
        "messages": [{"role": "user", "content": "And what was its status?"}],
    })
    assert second.status_code == 200
    assert seen_requests[1][1:] == [
        {"role": "user", "content": "What is the latest training job?"},
        {"role": "assistant", "content": "saved reply 1"},
        {"role": "user", "content": "And what was its status?"},
    ]
    assert client.get("/api/v1/train/ai/conversation/not-a-uuid").status_code == 422
