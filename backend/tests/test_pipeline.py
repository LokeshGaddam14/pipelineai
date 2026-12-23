import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.agents import crew, sources
from backend.core import database as db
from backend.core import llm
from backend.core import pipeline as pl
import backend.main as main
from backend.tests.conftest import reset_db

GOOD_BODY = ("Hi Sam,\n\nSaw Acme turns messy invoices into clean books. "
             "I built ReconciliationOS (n8n + Groq) for a similar problem. "
             "I could prototype an agent that auto-matches your customers' bank lines in a week.\n\n"
             "Want me to send a one-page plan?\n\nLokesh")


def fake_ask_json(system: str, user: str, retries: int = 2, label: str = "") -> dict:
    if system.startswith("You are the Researcher."):
        return {"what_they_do": "Turns invoices into books", "specific_details": [{"fact": "Invoice matching", "evidence": "we match invoices"}]}
    if system.startswith("You are the Founder Analyst."):
        return {"likely_pains": ["Manual matching"], "agentic_opportunity": "auto-match bank lines", "confidence": "medium"}
    if system.startswith("You are the Writer writing a FOLLOW-UP"):
        return {"body": "Hi Sam, one detail: the agent would flag unmatched lines for you to approve. If it's not a priority, no worries.\n\nLokesh"}
    if system.startswith("You are the Writer"):
        body = "Hi Sam, " + "word " * 200 if "BADDRAFT" in user_state["mode"] and "REJECTED" not in user else GOOD_BODY
        if user_state["mode"] == "ALWAYS_BAD":
            body = "Hi Sam, I hope this finds you well. " + GOOD_BODY
        return {"subject": "invoice matching idea", "body": body, "preview_text": "idea for Acme"}
    if system.startswith("You are the Auditor fact-checking"):
        return {"pass": True, "problems": [], "tone_flags": []}
    return {}


user_state = {"mode": "GOOD"}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    reset_db()
    user_state["mode"] = "GOOD"
    monkeypatch.setattr(llm, "ask_json", fake_ask_json)
    monkeypatch.setattr(crew, "scrape_site", lambda url, **kw: "[PAGE] Acme: we match invoices. " if "nosite" not in url else "")
    monkeypatch.setattr(crew.time, "sleep", lambda s: None)
    monkeypatch.setattr(pl.time, "sleep", lambda s: None)
    monkeypatch.setattr(pl.hunter, "domain_search", lambda d: {"name": "Sam Lee", "title": "Founder", "email": "sam@acme.com"} if d == "acme.com" else {})
    monkeypatch.setattr(pl.hunter, "find_email", lambda f, l, d: "")


SENDER = {"name": "Lokesh Gaddam", "first_name": "Lokesh", "proof_points": ["ReconciliationOS"], "skills": ["n8n", "Groq"]}


def test_extract_json_variants():
    assert llm.extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.extract_json('Sure! Here you go: {"a": {"b": 2}} hope it helps') == {"a": {"b": 2}}
    assert llm.extract_json("no json here") == {}
    assert llm.extract_json("") == {}
    assert llm.extract_json("[1,2]") == {}


def test_hn_parser():
    html = 'Acme (YC S24) | AI Engineer | Remote | <a href="https:&#x2F;&#x2F;acme.com" rel="nofollow">https:&#x2F;&#x2F;acme.com</a><p>We build agents'
    lead = sources.parse_hn_comment(html)
    assert lead and lead["company"] == "Acme" and lead["website"] == "https://acme.com"
    assert sources.parse_hn_comment("no pipes here") is None
    only_board = 'Foo | Eng | https://jobs.lever.co/foo'
    assert sources.parse_hn_comment(only_board) is None


def test_csv_source():
    text = "name,title,company,email,website,linkedin\nSam Lee,Founder,Acme,,acme.com,\n,,NoSite,,,\n"
    leads = sources.csv_leads(text)
    assert len(leads) == 1 and leads[0]["company"] == "Acme" and leads[0]["source"] == "csv"


def test_migration_from_old_schema(tmp_path, monkeypatch):
    old = tmp_path / "old.db"
    c = sqlite3.connect(old)
    c.execute("CREATE TABLE leads (id VARCHAR PRIMARY KEY, name VARCHAR, title VARCHAR, company VARCHAR, email VARCHAR, website VARCHAR, linkedin VARCHAR, company_summary TEXT, pain_points TEXT, personalization_hook TEXT, email_subject VARCHAR, email_body TEXT, email_preview VARCHAR, contact_id VARCHAR, status VARCHAR, created_at DATETIME)")
    c.execute("INSERT INTO leads (id,name,company,status,pain_points) VALUES ('x','Old Lead','OldCo','success','[]')")
    c.commit(); c.close()
    from sqlalchemy import create_engine
    eng = create_engine(f"sqlite:///{old}")
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(db, "SessionLocal", db.sessionmaker(bind=eng))
    db.init_db()
    leads = db.get_all_leads()
    assert leads[0]["name"] == "Old Lead" and leads[0]["notes"] == "" and leads[0]["persona_notes"] == {}


def test_good_lead_becomes_drafted_with_notes():
    out = pl.process_lead({"company": "Acme", "website": "acme.com", "domain": "acme.com", "name": "", "email": ""}, SENDER)
    assert out["status"] == "drafted"
    assert out["name"] == "Sam Lee" and out["email"] == "sam@acme.com"
    assert out["persona_notes"]["audit"]["pass"] is True
    assert "writer" not in out["email_body"].lower()


def test_banned_phrase_fails_closed_after_one_redraft():
    user_state["mode"] = "ALWAYS_BAD"
    out = pl.process_lead({"company": "Acme", "website": "acme.com", "domain": "acme.com", "name": "", "email": ""}, SENDER)
    assert out["status"] == "needs_review"
    assert out["persona_notes"]["redrafts"] == 1
    assert "banned phrase" in out["notes"]


def test_unreadable_site_is_error_and_no_founder_is_needs_contact():
    a = pl.process_lead({"company": "Ghost", "website": "nosite.io", "domain": "acme.com", "name": "", "email": ""}, SENDER)
    assert a["status"] == "error"
    b = pl.process_lead({"company": "Other", "website": "other.com", "domain": "other.com", "name": "", "email": ""}, SENDER)
    assert b["status"] == "needs_contact"


def test_audit_fails_closed_when_model_returns_nothing(monkeypatch):
    def flaky(system, user, retries=2, label=""):
        return {} if system.startswith("You are the Auditor fact-checking") else fake_ask_json(system, user, label=label)
    monkeypatch.setattr(llm, "ask_json", flaky)
    out = pl.process_lead({"company": "Acme", "website": "acme.com", "domain": "acme.com", "name": "", "email": ""}, SENDER)
    assert out["status"] == "needs_review"


def test_full_run_saves_and_dedupes(monkeypatch):
    csv_text = "name,title,company,email,website,linkedin\n,,Acme,,acme.com,\n"
    icp = {"source": "csv", "csv_text": csv_text}
    monkeypatch.setattr(pl, "load_sender_profile", lambda: SENDER)
    progress = []
    r1 = pl.run_pipeline(icp, 5, on_progress=lambda **kw: progress.append(kw))
    assert len(r1) == 1 and r1[0]["status"] == "drafted"
    assert len(db.get_all_leads()) == 1
    assert progress[0]["total"] == 1
    r2 = pl.run_pipeline(icp, 5)
    assert r2 == []  # same company is skipped


# ---------------- API ----------------
H = {"X-API-Key": "test-key"}


@pytest.fixture
def client():
    return TestClient(main.app)


def _seed(status="drafted", email="sam@acme.com"):
    return db.save_lead({"name": "Sam", "company": "Acme", "email": email, "website": "acme.com",
                         "email_subject": "hi", "email_body": "Hi Sam", "status": status})


def test_auth(client, monkeypatch):
    assert client.get("/leads").status_code == 401
    assert client.get("/leads", headers={"X-API-Key": "nope"}).status_code == 401
    assert client.get("/leads", headers=H).status_code == 200
    assert client.get("/health").status_code == 200
    monkeypatch.setattr(main.config, "APP_API_KEY", "")
    assert client.get("/leads", headers=H).status_code == 503


def test_edit_and_status_rules(client):
    lid = _seed()
    r = client.put(f"/leads/{lid}", json={"email_body": "Edited", "status": "approved"}, headers=H)
    assert r.status_code == 200 and r.json()["email_body"] == "Edited" and r.json()["status"] == "approved"
    assert client.put(f"/leads/{lid}", json={"status": "bogus"}, headers=H).status_code == 400
    assert client.put(f"/leads/{lid}", json={"status": "sent"}, headers=H).status_code == 400
    assert client.put("/leads/missing", json={"notes": "x"}, headers=H).status_code == 404


def test_send_rules(client, monkeypatch):
    lid = _seed(status="drafted")
    assert client.post(f"/leads/{lid}/send", headers=H).status_code == 400  # not approved
    db.update_lead(lid, {"status": "approved"})
    r = client.post(f"/leads/{lid}/send", headers=H)
    assert r.json()["dry_run"] is True and db.get_lead(lid)["status"] == "approved"  # dry run changes nothing

    monkeypatch.setattr(main.config, "SEND_DRY_RUN", False)
    monkeypatch.setattr(main.mailer, "smtp_configured", lambda: True)
    sent = []
    monkeypatch.setattr(main.mailer, "send_email", lambda to, s, b: sent.append(to))
    assert client.post(f"/leads/{lid}/send", headers=H).json()["sent"] is True
    assert db.get_lead(lid)["status"] == "sent" and sent == ["sam@acme.com"]

    # failure must NOT mark as sent
    lid2 = _seed(status="approved", email="b@x.com")
    def boom(*a): raise RuntimeError("smtp down")
    monkeypatch.setattr(main.mailer, "send_email", boom)
    assert client.post(f"/leads/{lid2}/send", headers=H).status_code == 502
    assert db.get_lead(lid2)["status"] == "approved"

    # daily cap (set to 2 in conftest)
    monkeypatch.setattr(main.mailer, "send_email", lambda to, s, b: None)
    lid3 = _seed(status="approved", email="c@x.com")
    assert client.post(f"/leads/{lid2}/send", headers=H).status_code == 200
    assert client.post(f"/leads/{lid3}/send", headers=H).status_code == 429


def test_run_validation_and_job_lifecycle(client):
    assert client.post("/pipeline/run", json={"source": "csv", "csv_text": ""}, headers=H).status_code == 400
    assert client.post("/pipeline/run", json={"source": "nope"}, headers=H).status_code == 400
    assert client.get("/pipeline/status/zzz", headers=H).status_code == 404
    db.create_job("j1"); db.update_job("j1", status="running")
    assert client.post("/pipeline/run", json={"source": "hn_hiring"}, headers=H).status_code == 409
    db.init_db()  # simulates restart
    assert db.get_job("j1")["status"] == "failed"


def test_analytics(client):
    _seed("sent"); _seed("replied", "r@x.com"); _seed("drafted", "d@x.com")
    s = client.get("/analytics/summary", headers=H).json()
    assert s["total_leads"] == 3 and s["sent"] == 1 and s["replied"] == 1 and s["reply_rate"] == 50.0


# ---------------- v2.1: redraft, follow-up, verify, opt-out ----------------
from datetime import timedelta
from backend.integrations import mailer


def _seed_full(status="drafted", email="sam@acme.com", with_notes=True):
    return db.save_lead({
        "name": "Sam Lee", "company": "Acme", "email": email, "website": "acme.com",
        "email_subject": "invoice matching idea", "email_body": "Hi Sam, old body", "status": status,
        "persona_notes": {"facts": {"what_they_do": "Turns invoices into books"}, "read": {"agentic_opportunity": "auto-match"}} if with_notes else {},
    })


def _age_sent(lead_id, days):
    s = db.SessionLocal()
    l = s.get(db.Lead, lead_id)
    l.sent_at = db._utcnow() - timedelta(days=days)
    s.commit(); s.close()


def test_redraft_uses_saved_research_and_instruction(client):
    seen = {}
    orig = llm.ask_json
    def spy(system, user, retries=2, label=""):
        if system.startswith("You are the Writer writing a"):
            pass
        if system.startswith("You are the Writer"):
            seen["user"] = user
        return orig(system, user, label=label)
    llm.ask_json = spy
    try:
        lid = _seed_full()
        r = client.post(f"/leads/{lid}/redraft", json={"instruction": "make it warmer"}, headers=H)
    finally:
        llm.ask_json = orig
    assert r.status_code == 200
    assert r.json()["email_body"].startswith("Hi Sam,") and r.json()["status"] == "drafted"
    assert "make it warmer" in seen["user"]
    assert r.json()["persona_notes"]["audit"]["pass"] is True
    assert r.json()["persona_notes"]["facts"]["what_they_do"]  # research kept


def test_redraft_blocked_when_sent_or_no_research(client):
    assert client.post(f"/leads/{_seed_full('sent', 'a@x.com')}/redraft", json={}, headers=H).status_code == 400
    assert client.post(f"/leads/{_seed_full('drafted', 'b@x.com', with_notes=False)}/redraft", json={}, headers=H).status_code == 400


def test_followup_flow(client, monkeypatch):
    lid = _seed_full("drafted")
    assert client.post(f"/leads/{lid}/followup/draft", headers=H).status_code == 400  # not sent yet
    db.mark_sent(lid, "<orig@gmail.com>")
    _age_sent(lid, 1)
    d = client.post(f"/leads/{lid}/followup/draft", headers=H)
    assert d.status_code == 200 and "unmatched lines" in d.json()["followup_body"]
    assert client.post(f"/leads/{lid}/followup/send", headers=H).status_code == 400  # too early (1 day < 3)

    _age_sent(lid, 5)
    monkeypatch.setattr(main.config, "DAILY_SEND_CAP", 50)
    dry = client.post(f"/leads/{lid}/followup/send", headers=H).json()
    assert dry["dry_run"] is True and db.get_lead(lid)["followup_sent_at"] == ""

    monkeypatch.setattr(main.config, "SEND_DRY_RUN", False)
    monkeypatch.setattr(main.mailer, "smtp_configured", lambda: True)
    calls = []
    monkeypatch.setattr(main.inbox, "sync_replies", lambda: {"replied": []})
    monkeypatch.setattr(main.mailer, "send_email", lambda to, subj, body, **kw: calls.append((to, subj, kw)) or "<id2>")
    assert client.post(f"/leads/{lid}/followup/send", headers=H).json()["sent"] is True
    to, subj, kw = calls[0]
    assert subj == "Re: invoice matching idea" and kw["in_reply_to"] == "<orig@gmail.com>" and kw["include_opt_out"] is False
    assert client.post(f"/leads/{lid}/followup/send", headers=H).status_code == 400  # only one follow-up ever


def test_followup_failed_send_not_recorded(client, monkeypatch):
    lid = _seed_full("drafted"); db.mark_sent(lid, "<o>"); _age_sent(lid, 6)
    db.update_lead(lid, {"followup_body": "Hi Sam, short."})
    monkeypatch.setattr(main.config, "DAILY_SEND_CAP", 50)
    monkeypatch.setattr(main.config, "SEND_DRY_RUN", False)
    monkeypatch.setattr(main.mailer, "smtp_configured", lambda: True)
    def boom(*a, **k): raise RuntimeError("down")
    monkeypatch.setattr(main.mailer, "send_email", boom)
    assert client.post(f"/leads/{lid}/followup/send", headers=H).status_code == 502
    assert db.get_lead(lid)["followup_sent_at"] == ""


def test_verify_before_send_blocks_invalid_addresses(client, monkeypatch):
    lid = _seed_full("approved")
    monkeypatch.setattr(main.config, "DAILY_SEND_CAP", 50)
    monkeypatch.setattr(main.config, "SEND_DRY_RUN", False)
    monkeypatch.setattr(main.config, "VERIFY_BEFORE_SEND", True)
    monkeypatch.setattr(main.mailer, "smtp_configured", lambda: True)
    monkeypatch.setattr(main.hunter, "verify_email", lambda e: "invalid")
    sent = []
    monkeypatch.setattr(main.mailer, "send_email", lambda *a, **k: sent.append(1) or "<x>")
    assert client.post(f"/leads/{lid}/send", headers=H).status_code == 400
    assert not sent and db.get_lead(lid)["status"] == "approved"
    monkeypatch.setattr(main.hunter, "verify_email", lambda e: "valid")
    assert client.post(f"/leads/{lid}/send", headers=H).json()["sent"] is True
    assert db.get_lead(lid)["message_id"] == "<x>"


def test_followups_count_toward_daily_cap():
    lid = _seed_full("drafted"); db.mark_sent(lid, "<o>")
    db.update_lead(lid, {"followup_body": "x"}); db.mark_followup_sent(lid)
    assert db.count_sent_last_24h() == 2


def test_opt_out_line_only_on_first_email(monkeypatch):
    monkeypatch.setattr(mailer, "SMTP_USER", "me@gmail.com")
    first = mailer.build_message("a@b.com", "s", "Hi A,\n\nIdea.\n\nLokesh").get_content()
    assert "P.S. If this isn't relevant" in first and "lokeshgaddam14.github.io" in first
    follow = mailer.build_message("a@b.com", "Re: s", "Hi A.", in_reply_to="<o@g>", include_opt_out=False)
    assert "P.S." not in follow.get_content() and follow["In-Reply-To"] == "<o@g>" and follow["References"] == "<o@g>"
    assert first and mailer.build_message("a@b.com", "s", "x")["Message-ID"].endswith("@gmail.com>")


def test_csv_with_trailing_commas_extra_columns_and_short_rows_does_not_crash():
    text = ("Name,Title,Company,Email,Website,LinkedIn\n"
            ",,Acme,,acme.com,,\n"                            # trailing comma: 7 fields for a 6 column header
            "Sam Lee,Founder,Beta,sam@beta.com,beta.io,https://l.in/sam,extra,more\n"
            "Cy,Founder,Gamma\n"                              # short row: no website, skipped
            '"Doe, Jane",CEO,"Delta, Inc",,delta.io,\n')      # quoted commas
    leads = sources.csv_leads("\ufeff" + text)                # also a spreadsheet's byte order mark
    assert [l["company"] for l in leads] == ["Acme", "Beta", "Delta, Inc"]
    assert leads[2]["name"] == "Doe, Jane" and leads[1]["email"] == "sam@beta.com"


def test_csv_header_case_and_spacing_do_not_matter():
    leads = sources.csv_leads(" COMPANY , Website \nAcme,acme.com\n")
    assert leads and leads[0]["company"] == "Acme"


def test_empty_research_stops_the_crew_before_any_email_is_written(monkeypatch):
    seen = []
    def only_mike_fails(system, user, retries=2, label=""):
        seen.append(label)
        return {} if label == "research" else fake_ask_json(system, user, label=label)
    monkeypatch.setattr(llm, "ask_json", only_mike_fails)
    out = pl.process_lead({"company": "Acme", "website": "acme.com", "domain": "acme.com", "name": "", "email": ""}, SENDER)
    assert out["status"] == "error" and "no email was written" in out["notes"]
    assert seen == ["research"]  # Jane, Harvey and the checker were never called


def test_model_factcheck_is_not_paid_for_when_the_rules_already_rejected_the_draft(monkeypatch):
    seen = []
    def spy(system, user, retries=2, label=""):
        seen.append(label)
        if label == "write":
            return {"subject": "idea", "body": "Hi Sam, we cut costs 60% for Stripe. Want a plan?"}
        return fake_ask_json(system, user, label=label)
    monkeypatch.setattr(llm, "ask_json", spy)
    out = pl.process_lead({"company": "Acme", "website": "acme.com", "domain": "acme.com", "name": "", "email": ""}, SENDER)
    assert out["status"] == "needs_review"
    assert "audit_check" not in seen and seen.count("write") == 2  # original + one redraft, no audit calls
