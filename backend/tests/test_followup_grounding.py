"""Follow-up emails must be fact-checked like first emails."""
from backend.agents import crew

LEAD = {"name": "Asha Rao", "company": "Acme", "email_subject": "hello", "email_body": "I built a lead tool."}


def _write(monkeypatch, body):
    monkeypatch.setattr(crew.llm, "ask_json", lambda *a, **k: {"body": body})
    return crew.write_followup(LEAD, {"name": "Lokesh"})["problems"]


def test_invented_claim_is_flagged(monkeypatch):
    problems = " ".join(_write(monkeypatch, "Hi Asha, we helped Stripe cut costs 40%."))
    assert "Stripe" in problems and "40%" in problems


def test_honest_followup_passes(monkeypatch):
    assert _write(monkeypatch, "Hi Asha, is the lead tool useful for Acme?") == []
