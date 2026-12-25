"""A founder must never get the same first email twice."""
import threading
import time
import uuid

import pytest
from fastapi import HTTPException

from backend import main


def _approved_lead():
    return main.db.save_lead({"company": f"Co-{uuid.uuid4()}", "email": "a@example.com",
                              "email_subject": "hi", "email_body": "body", "status": "approved"})


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def fake_send(*args, **kwargs):
        time.sleep(0.2)  # slow mail server, so two requests overlap
        calls.append(args)
        return "<id@test>"

    monkeypatch.setattr(main.config, "SEND_DRY_RUN", False)
    monkeypatch.setattr(main.config, "VERIFY_BEFORE_SEND", False)
    monkeypatch.setattr(main.config, "DAILY_SEND_CAP", 1000)
    monkeypatch.setattr(main.mailer, "smtp_configured", lambda: True)
    monkeypatch.setattr(main.mailer, "send_email", fake_send)
    return calls


def test_sent_lead_cannot_be_reapproved(sent):
    lead_id = _approved_lead()
    main.send_lead(lead_id)
    for status in ("approved", "drafted", "skipped"):
        with pytest.raises(HTTPException):
            main.edit_lead(lead_id, main.LeadUpdate(status=status))
    assert len(sent) == 1


def test_two_clicks_send_once(sent):
    lead_id = _approved_lead()

    def click():
        try:
            main.send_lead(lead_id)
        except HTTPException:
            pass

    threads = [threading.Thread(target=click) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(sent) == 1
