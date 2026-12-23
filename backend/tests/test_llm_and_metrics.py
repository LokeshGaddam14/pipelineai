import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

import backend.main as main
from backend.agents import crew, personas
from backend.core import database as db
from backend.core import llm, metrics
from backend.core import pipeline as pl
from backend.tests.conftest import reset_db

H = {"X-API-Key": "test-key"}
USAGE = {"input_tokens": 100, "output_tokens": 40, "total_tokens": 140}


class FakeChat:
    """Stands in for ChatGroq. `script` is a list of replies or exceptions, consumed in order."""
    def __init__(self, script):
        self.script, self.calls = list(script), 0

    def invoke(self, messages):
        self.calls += 1
        item = self.script.pop(0) if self.script else AIMessage(content="{}")
        if isinstance(item, Exception):
            raise item
        return item


def ok(payload):
    return AIMessage(content=json.dumps(payload), usage_metadata=USAGE)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm, "GROQ_MODEL", "primary-model")
    monkeypatch.setattr(llm, "GROQ_FALLBACK_MODEL", "")


def install(monkeypatch, **chats):
    monkeypatch.setattr(llm, "_get_llm", lambda model: chats[model])


def test_successful_call_records_tokens_latency_and_label(monkeypatch):
    install(monkeypatch, **{"primary-model": FakeChat([ok({"a": 1})])})
    calls = llm.begin_run()
    assert llm.ask_json("s", "u", label="research") == {"a": 1}
    s = llm.summarize(calls)
    assert s["calls"] == 1 and s["input_tokens"] == 100 and s["output_tokens"] == 40
    assert s["models"] == ["primary-model"] and s["fallback_used"] is False
    assert s["by_persona"]["research"]["calls"] == 1


def test_invalid_json_is_retried_and_both_attempts_are_recorded(monkeypatch):
    install(monkeypatch, **{"primary-model": FakeChat([AIMessage(content="not json"), ok({"a": 1})])})
    calls = llm.begin_run()
    assert llm.ask_json("s", "u", label="x") == {"a": 1}
    assert [c["ok"] for c in calls] == [False, True] and calls[0]["error"] == "invalid_json"


def test_fallback_model_takes_over_when_primary_keeps_failing(monkeypatch):
    monkeypatch.setattr(llm, "GROQ_FALLBACK_MODEL", "backup-model")
    primary = FakeChat([RuntimeError("429"), RuntimeError("429")])
    backup = FakeChat([ok({"saved": True})])
    install(monkeypatch, **{"primary-model": primary, "backup-model": backup})
    calls = llm.begin_run()
    assert llm.ask_json("s", "u", retries=1, label="x") == {"saved": True}
    s = llm.summarize(calls)
    assert s["fallback_used"] is True and s["models"] == ["backup-model", "primary-model"] and s["failed_calls"] == 2
    assert primary.calls == 2 and backup.calls == 1


def test_without_a_fallback_it_gives_up_with_an_empty_dict(monkeypatch):
    chat = FakeChat([RuntimeError("down")] * 5)
    install(monkeypatch, **{"primary-model": chat})
    assert llm.ask_json("s", "u", retries=2, label="x") == {}
    assert chat.calls == 3


def test_prompt_version_is_a_stable_short_fingerprint():
    assert len(personas.PROMPT_VERSION) == 8 and personas.PROMPT_VERSION == personas.PROMPT_VERSION.lower()


# ---------- end to end through the REAL llm.ask_json, with only the network model faked ----------
def reply_for(messages):
    system = messages[0][1]
    if system.startswith("You are the Researcher."):
        return ok({"what_they_do": "Turns invoices into books", "specific_details": [{"fact": "Invoice matching", "evidence": "we match invoices"}]})
    if system.startswith("You are the Founder Analyst."):
        return ok({"likely_pains": ["Manual matching"], "agentic_opportunity": "auto-match bank lines", "confidence": "medium"})
    if system.startswith("You are the Writer"):
        return ok({"subject": "invoice matching idea", "preview_text": "p",
                   "body": "Hi Sam,\n\nSaw Acme turns messy invoices into clean books. I could prototype an agent that auto-matches bank lines in a week.\n\nWant me to send a one-page plan?\n\nLokesh"})
    if system.startswith("You are the Auditor fact-checking"):
        return ok({"pass": True, "problems": [], "tone_flags": []})
    return AIMessage(content="{}")


class Scripted:
    def invoke(self, messages):
        return reply_for(messages)


def test_full_lead_through_the_real_llm_layer_records_run_metrics(monkeypatch):
    reset_db()
    monkeypatch.setattr(llm, "_get_llm", lambda model: Scripted())
    monkeypatch.setattr(crew, "scrape_site", lambda url, **kw: "[PAGE] Acme: we match invoices. ")
    monkeypatch.setattr(pl.hunter, "domain_search", lambda d: {"name": "Sam Lee", "title": "Founder", "email": "sam@acme.com"})
    sender = {"name": "Lokesh Gaddam", "first_name": "Lokesh", "proof_points": []}
    out = pl.process_lead({"company": "Acme", "website": "acme.com", "domain": "acme.com", "name": "", "email": ""}, sender)
    assert out["status"] == "drafted"
    m = out["persona_notes"]["metrics"]
    assert m["calls"] == 4 and m["input_tokens"] == 400 and m["output_tokens"] == 160
    assert set(m["by_persona"]) == {"research", "analyze", "write", "audit_check"}
    assert out["persona_notes"]["prompt_version"] == personas.PROMPT_VERSION


# ---------- API surface ----------
@pytest.fixture
def client():
    reset_db()
    return TestClient(main.app)


def test_metrics_endpoint_is_protected_and_exposes_the_counters(client, monkeypatch):
    assert client.get("/metrics").status_code == 401
    metrics.LEADS.labels("drafted").inc()
    install(monkeypatch, **{"primary-model": FakeChat([ok({"a": 1})])})
    llm.ask_json("s", "u", label="write")
    body = client.get("/metrics", headers=H).text
    assert 'pipelineai_leads_total{status="drafted"}' in body
    assert 'pipelineai_llm_calls_total{outcome="ok",persona="write"}' in body
    assert "pipelineai_llm_tokens_total" in body and "pipelineai_llm_latency_seconds_bucket" in body


def test_analytics_aggregates_token_usage(client):
    for i, m in enumerate([{"calls": 4, "input_tokens": 400, "output_tokens": 160, "latency_ms": 2000, "fallback_used": False},
                           {"calls": 6, "input_tokens": 600, "output_tokens": 240, "latency_ms": 4000, "fallback_used": True}]):
        db.save_lead({"name": f"N{i}", "company": f"C{i}", "email": f"{i}@x.com", "status": "drafted", "persona_notes": {"metrics": m}})
    db.save_lead({"name": "NoMetrics", "company": "Z", "status": "needs_contact"})
    u = client.get("/analytics/summary", headers=H).json()["llm_usage"]
    assert u == {"leads_measured": 2, "input_tokens": 1000, "output_tokens": 400, "avg_calls_per_lead": 5.0,
                 "avg_latency_ms_per_lead": 3000, "leads_that_used_fallback_model": 1}
