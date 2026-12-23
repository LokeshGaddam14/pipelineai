"""Runs 20 simulated leads through the REAL pipeline (discovery, contact lookup, crew, audit, database).
Only the outside world is scripted: model replies, website text, Hunter. Token counts are therefore fake and not reported."""
import json
import re
import sys

from langchain_core.messages import AIMessage

from backend.agents import crew
from backend.core import database as db
from backend.core import llm
from backend.core import pipeline as pl

SCENARIOS = {  # company -> (scenario, expected final status)
    **{c: ("normal", "drafted") for c in ["Brightloop", "Cobaltly", "Dunmore", "Everpath", "Fernwell", "Gridlark", "Harborly", "Ironvale", "Juniperly", "Kestrelio"]},
    **{c: ("writer_invents_stats", "needs_review") for c in ["Lumenx", "Marlowe", "Nightjar"]},
    **{c: ("website_unreachable", "error") for c in ["Oakhaven", "Pinegrove"]},
    **{c: ("founder_not_found", "needs_contact") for c in ["Quillon", "Ravenly"]},
    "Stoneway": ("research_returns_garbage", "error"),
    "Tidewell": ("founder_has_no_email", "needs_email"),
    "Umberly": ("fact_checker_returns_nothing", "needs_review"),
}
SENDER = {"name": "Lokesh Gaddam", "first_name": "Lokesh", "skills": ["n8n", "Groq"], "proof_points": ["Built ReconciliationOS"]}
USAGE = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}


def company_in(text):
    return next((c for c in SCENARIOS if c in text), None)


class ScriptedModel:
    def invoke(self, messages):
        system, user = messages[0][1], messages[1][1]
        company = company_in(user)
        scenario = SCENARIOS.get(company, ("normal",))[0]
        first = re.search(r"Founder first name: (\S+)", user)
        if system.startswith("You are the Researcher."):
            if scenario == "research_returns_garbage":
                return AIMessage(content="I could not read that page, sorry!", usage_metadata=USAGE)
            return self._json({"what_they_do": f"{company} turns invoices into clean books",
                               "specific_details": [{"fact": "Invoice matching", "evidence": "we match invoices"}]})
        if system.startswith("You are the Founder Analyst."):
            return self._json({"likely_pains": ["Manual matching"], "agentic_opportunity": "auto-match bank lines", "confidence": "medium"})
        if system.startswith("You are the Writer"):
            name = first.group(1) if first else "there"
            claim = " Teams like yours cut close time by 60%." if scenario == "writer_invents_stats" else ""
            return self._json({"subject": "invoice matching idea", "preview_text": "p",
                               "body": f"Hi {name},\n\nSaw {company} turns invoices into clean books. I could prototype an agent that auto-matches bank lines in a week.{claim}\n\nWant me to send a one-page plan?\n\nLokesh"})
        if system.startswith("You are the Auditor fact-checking"):
            if scenario == "fact_checker_returns_nothing":
                return AIMessage(content="", usage_metadata=USAGE)
            return self._json({"pass": True, "problems": [], "tone_flags": []})
        return AIMessage(content="{}", usage_metadata=USAGE)

    @staticmethod
    def _json(d):
        return AIMessage(content=json.dumps(d), usage_metadata=USAGE)


def hunter_stub(domain):
    company = next((c for c in SCENARIOS if c.lower() in domain), None)
    scenario = SCENARIOS.get(company, ("normal",))[0]
    if scenario == "founder_not_found":
        return {}
    email = "" if scenario == "founder_has_no_email" else f"sam@{domain}"
    return {"name": "Sam Lee", "title": "Founder", "email": email}


def main():
    db.Base.metadata.drop_all(bind=db.engine)
    from sqlalchemy import text
    with db.engine.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS alembic_version"))
    db.init_db()
    llm._get_llm = lambda model: ScriptedModel()
    llm.time.sleep = lambda s: None
    crew.time.sleep = lambda s: None
    pl.time.sleep = lambda s: None
    crew.scrape_site = lambda url, **kw: "" if any(c.lower() in url for c in ("oakhaven", "pinegrove")) else "[PAGE] we match invoices for small teams"
    pl.hunter.domain_search = hunter_stub
    pl.load_sender_profile = lambda: SENDER

    rows = "name,title,company,email,website,linkedin\n" + "\n".join(f",,{c},,{c.lower()}.example,," for c in SCENARIOS)
    pl.run_pipeline({"source": "csv", "csv_text": rows}, max_leads=25)

    out, bad = [], 0
    by_company = {l["company"]: l for l in db.get_all_leads()}
    for company, (scenario, expected) in SCENARIOS.items():
        lead = by_company[company]
        m = (lead["persona_notes"] or {}).get("metrics", {})
        redrafts = (lead["persona_notes"] or {}).get("redrafts", 0)
        out.append((scenario, company, expected, lead["status"], redrafts, m.get("calls", 0)))
        bad += lead["status"] != expected
    print(json.dumps(out))
    print("MISMATCHES", bad)
    # second run: nothing new should be processed
    again = pl.run_pipeline({"source": "csv", "csv_text": rows}, max_leads=25)
    print("SECOND_RUN_PROCESSED", len(again))
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
