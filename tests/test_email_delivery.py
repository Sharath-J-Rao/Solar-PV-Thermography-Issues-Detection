"""Gmail outbox regression coverage without network access."""
from thermoai import email_delivery as mail


def test_retry_and_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_EMAIL_ENABLED", "1")
    with mail.connect(tmp_path) as db:
        db.execute("INSERT INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,?,?)",
                   ("test", "job", b"{}", "queued", 0))
    calls = []
    monkeypatch.setattr(mail, "send", lambda *args: calls.append(args))
    mail.process_one(tmp_path)
    mail.process_one(tmp_path)
    assert len(calls) == 1
    assert mail.history(tmp_path)[0]["state"] == "sent"


def test_interrupted_delivery_requires_explicit_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_EMAIL_ENABLED", "1")
    with mail.connect(tmp_path) as db:
        db.execute("INSERT INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,?,?)",
                   ("test", "job", b"{}", "sending", 0))
    mail.process_one(tmp_path)
    assert mail.history(tmp_path)[0]["state"] == "uncertain"
    assert mail.retry(tmp_path, "test")
    assert mail.history(tmp_path)[0]["state"] == "queued"


def test_disabled_outbox_does_not_create_database(tmp_path, monkeypatch):
    monkeypatch.delenv("SOLARPV_EMAIL_ENABLED", raising=False)
    mail.process_one(tmp_path)
    assert not (tmp_path / "email_outbox.sqlite3").exists()
