"""Gmail outbox regression coverage without network access."""
from unittest.mock import create_autospec
from thermoai import email_delivery as mail


def test_retry_and_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_EMAIL_ENABLED", "1")
    with mail.connect(tmp_path) as db:
        db.execute("INSERT INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,?,?)",
                   ("test", "job", b"{}", "queued", 0))
    calls = []
    mock_send = create_autospec(mail.send, spec_set=True, side_effect=lambda payload, job_id, key, *, home=None: calls.append((payload, job_id, key, home)))
    monkeypatch.setattr(mail, "send", mock_send)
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


def test_failure_notification_deduplicated(tmp_path):
    assert mail.enqueue_failure(tmp_path, "job") == mail.enqueue_failure(tmp_path, "job")
    assert len(mail.history(tmp_path)) == 1


def test_uncertain_provider_outcome_not_retried(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_EMAIL_ENABLED", "1")
    key = mail.enqueue_failure(tmp_path, "job")
    calls = []

    def _send(payload, job_id, delivery_key, *, home=None):
        calls.append((payload, job_id, delivery_key, home))
        raise mail.UncertainDeliveryError("unknown")

    monkeypatch.setattr(mail, "send", create_autospec(mail.send, spec_set=True, side_effect=_send))
    mail.process_one(tmp_path)
    mail.process_one(tmp_path)
    assert len(calls) == 1
    assert mail.history(tmp_path)[0]["state"] == "uncertain"
    assert mail.retry(tmp_path, key)


def test_mixed_primary_assets_rejected(tmp_path):
    import pytest
    result = {"assets": [{"coordinate_space": "georeferenced"},
                         {"coordinate_space": "image_pixels"}]}
    with pytest.raises(ValueError, match="complete georeferenced"):
        mail.enqueue(tmp_path, "job", result)


def test_failed_primary_asset_rejected(tmp_path):
    import pytest
    result = {"assets": [{"coordinate_space": "georeferenced", "failed_tile_count": 1}]}
    with pytest.raises(ValueError, match="complete georeferenced"):
        mail.enqueue(tmp_path, "job", result)


def test_expired_delivery_cannot_overwrite_new_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_EMAIL_ENABLED", "1")
    key = mail.enqueue_failure(tmp_path, "job")

    def _send(payload, job_id, delivery_key, *, home=None):
        with mail.connect(tmp_path) as db:
            db.execute("UPDATE deliveries SET state='uncertain', next_at=0 WHERE id=?", (key,))
        assert mail.retry(tmp_path, key)

    monkeypatch.setattr(mail, "send", create_autospec(mail.send, spec_set=True, side_effect=_send))
    mail.process_one(tmp_path)
    assert mail.history(tmp_path)[0]["state"] == "queued"
