"""
The crew: a LangGraph state machine that runs the three personas in order.

  scrape (model picks pages) -> research -> analyze founder -> write -> audit
                                                              ^                     |
                                                              |_____ one retry _____|  if the audit fails

Every agent call goes through backend.core.llm.ask_json, so tests can swap the model out.
"""
import json
import time
from typing import TypedDict

from langgraph.graph import END, StateGraph

try:
    from backend.agents import grounding, personas
    from backend.core import llm
    from backend.core.scraper import scrape_site
except ModuleNotFoundError:
    from agents import grounding, personas
    from core import llm
    from core.scraper import scrape_site

MAX_REDRAFTS = 1
MAX_WORDS = 120
BANNED = [
    "harvey", "specter", "mike ross", "patrick jane", "suits",
    "hope this finds you", "i came across", "game-changer", "game changer",
    "synergy", "revolutionary", "in today's fast-paced",
]


class CrewState(TypedDict):
    lead: dict
    sender: dict
    site_text: str
    facts: dict
    read: dict
    draft: dict
    audit: dict
    redrafts: int


def choose_pages(home_text: str, links: list[str]) -> list[str]:
    """Let the model decide what to read next. The scraper rejects any URL that was not on the page."""
    user = f"HOMEPAGE TEXT:\n{home_text}\n\nLINKS:\n" + "\n".join(links)
    pages = llm.ask_json(personas.NAVIGATOR_PROMPT, user, label="navigate").get("pages")
    return [p for p in pages if isinstance(p, str)] if isinstance(pages, list) else []


def scrape_with_retry(url: str, retries: int = 2) -> str:
    for attempt in range(retries):
        text = scrape_site(url, choose=choose_pages)
        if text:
            return text
        time.sleep(2 ** attempt)
    return ""


def hard_checks(draft: dict, max_words: int = MAX_WORDS, sources: tuple = ()) -> list[str]:
    """Deterministic checks that do not depend on the model being honest.
    If `sources` (research facts, sender profile, lead) is given, numbers and names must be grounded in them."""
    problems = []
    body = (draft.get("body") or "")
    subject = (draft.get("subject") or "")
    if not body.strip():
        problems.append("empty body")
    words = len(body.split())
    if words > max_words:
        problems.append(f"too long ({words} words, max {max_words})")
    low = f"{subject} {body}".lower()
    for b in BANNED:
        if b in low:
            problems.append(f"contains banned phrase: '{b}'")
    if len(subject.split()) > 6:
        problems.append("subject longer than 6 words")
    if sources and body.strip():
        problems.extend(grounding.find_ungrounded(f"{subject}. {body}", *sources))
    return problems


# ---- nodes ----
def scrape_node(state: CrewState) -> dict:
    url = state["lead"].get("website", "")
    print(f"  [scrape] {url}")
    return {"site_text": scrape_with_retry(url)}


def research_node(state: CrewState) -> dict:
    if not state["site_text"]:
        return {"facts": {}}
    print("  [Researcher] reading")
    user = f"Company: {state['lead'].get('company', '')}\n\nWEBSITE TEXT:\n{state['site_text']}"
    return {"facts": llm.ask_json(personas.RESEARCHER_PROMPT, user, label="research")}


def analyst_node(state: CrewState) -> dict:
    if not state["facts"]:
        return {"read": {}}
    print("  [Founder Analyst] analyzing")
    lead = state["lead"]
    user = (
        f"Founder: {lead.get('name', '')} ({lead.get('title', '')}) at {lead.get('company', '')}\n"
        f"VERIFIED FACTS:\n{json.dumps(state['facts'], ensure_ascii=False)}"
    )
    return {"read": llm.ask_json(personas.ANALYST_PROMPT, user, label="analyze")}


def _writer_message(state: CrewState, feedback: list[str] | None) -> str:
    lead = state["lead"]
    msg = (
        f"Founder first name: {(lead.get('name') or '').split()[0] if lead.get('name') else ''}\n"
        f"Company: {lead.get('company', '')}\n"
        f"VERIFIED FACTS:\n{json.dumps(state['facts'], ensure_ascii=False)}\n\n"
        f"FOUNDER READ (hypotheses):\n{json.dumps(state['read'], ensure_ascii=False)}"
    )
    if feedback:
        msg += "\n\nYOUR PREVIOUS DRAFT WAS REJECTED. Fix these problems and write it again:\n- " + "\n- ".join(feedback)
    return msg


def writer_node(state: CrewState) -> dict:
    sender = state["sender"]
    first = (state["lead"].get("name") or "").split()[0] if state["lead"].get("name") else "there"
    system = personas.WRITER_PROMPT.format(
        sender_json=json.dumps({k: v for k, v in sender.items() if not k.startswith("_")}, indent=2),
        first_name=first,
    )
    audit = state.get("audit") or {}
    is_redraft = bool(audit) and not audit.get("pass", True)
    feedback = None
    if is_redraft:
        feedback = (audit.get("problems") or []) + (audit.get("tone_flags") or [])
        if not feedback:  # the checker failed the draft without saying why: still count it as a redraft
            feedback = ["The fact-check could not verify this draft. Use only the verified facts and the sender profile."]
    print(f"  [Writer] drafting{' (redraft)' if is_redraft else ''}")
    draft = llm.ask_json(system, _writer_message(state, feedback), label="write")
    return {"draft": draft, "redrafts": state.get("redrafts", 0) + (1 if is_redraft else 0)}


def audit_node(state: CrewState) -> dict:
    draft = state["draft"]
    print("  [Auditor] fact-checking the draft")
    sender_public = {k: v for k, v in state["sender"].items() if not k.startswith("_")}
    lead = state["lead"]
    lead_facts = {"company": lead.get("company"), "name": lead.get("name"), "title": lead.get("title"),
                  "website": lead.get("website")}
    problems = hard_checks(draft, sources=(state["facts"], state["read"], sender_public, lead_facts))
    llm_audit = {}
    if draft.get("body") and not problems:  # rules already failed it? don't pay a model to agree
        user = (
            f"VERIFIED COMPANY FACTS:\n{json.dumps(state['facts'], ensure_ascii=False)}\n\n"
            f"SENDER PROFILE:\n{json.dumps({k: v for k, v in state['sender'].items() if not k.startswith('_')})}\n\n"
            f"DRAFT EMAIL:\nSubject: {draft.get('subject', '')}\n\n{draft.get('body', '')}"
        )
        llm_audit = llm.ask_json(personas.AUDITOR_PROMPT, user, label="audit_check")
    model_problems = [str(p) for p in (llm_audit.get("problems") or [])]
    tone_flags = [str(t) for t in (llm_audit.get("tone_flags") or [])] + problems
    # If the model could not audit at all, fail closed: a human must look at it.
    passed = bool(llm_audit.get("pass", False)) and not problems and not model_problems
    return {"audit": {"pass": passed, "problems": model_problems, "tone_flags": tone_flags}}


def route_after_scrape(state: CrewState) -> str:
    return "research" if state["site_text"] else END


def route_after_research(state: CrewState) -> str:
    """No usable research means nothing true to write about, so stop instead of letting the writer improvise."""
    return "analyst" if state["facts"] else END


def route_after_audit(state: CrewState) -> str:
    if state["audit"].get("pass"):
        return END
    if state.get("redrafts", 0) < MAX_REDRAFTS and state["draft"].get("body"):
        return "writer"
    return END


def build_crew():
    g = StateGraph(CrewState)
    g.add_node("scrape", scrape_node)
    g.add_node("research", research_node)
    g.add_node("analyst", analyst_node)
    g.add_node("writer", writer_node)
    g.add_node("audit", audit_node)
    g.set_entry_point("scrape")
    g.add_conditional_edges("scrape", route_after_scrape, {"research": "research", END: END})
    g.add_conditional_edges("research", route_after_research, {"analyst": "analyst", END: END})
    g.add_edge("analyst", "writer")
    g.add_edge("writer", "audit")
    g.add_conditional_edges("audit", route_after_audit, {"writer": "writer", END: END})
    return g.compile()


_crew = None


def run_crew(lead: dict, sender: dict) -> dict:
    """Returns the lead with facts, founder read, email draft, and audit result attached."""
    global _crew
    if _crew is None:
        _crew = build_crew()
    calls = llm.begin_run()
    state = _crew.invoke({
        "lead": lead, "sender": sender, "site_text": "", "facts": {}, "read": {},
        "draft": {}, "audit": {}, "redrafts": 0,
    })
    facts, read, draft, audit = state["facts"], state["read"], state["draft"], state["audit"]
    details = facts.get("specific_details") or []
    hook = details[0].get("fact", "") if details and isinstance(details[0], dict) else ""
    pain = read.get("likely_pains") or []
    if not isinstance(pain, list):
        pain = [str(pain)]
    return {
        **lead,
        "company_summary": facts.get("what_they_do", ""),
        "pain_points": [str(p) for p in pain],
        "personalization_hook": hook,
        "email_subject": draft.get("subject", ""),
        "email_body": draft.get("body", ""),
        "email_preview": draft.get("preview_text", ""),
        "persona_notes": {
            "facts": facts, "read": read, "audit": audit, "redrafts": state.get("redrafts", 0),
            "metrics": llm.summarize(calls), "prompt_version": personas.PROMPT_VERSION,
        },
        "crew_ok": bool(draft.get("body")),
        "research_ok": bool(facts),
        "audit_pass": bool(audit.get("pass")),
        "scraped": bool(state["site_text"]),
    }


def _sender_json(sender: dict) -> str:
    return json.dumps({k: v for k, v in sender.items() if not k.startswith("_")}, indent=2)


def redraft(lead: dict, sender: dict, instruction: str = "") -> dict:
    """Rewrite a lead's email from its SAVED research (no new scraping). Optional instruction from you."""
    notes = lead.get("persona_notes") or {}
    facts, read = notes.get("facts") or {}, notes.get("read") or {}
    if not facts:
        raise ValueError("No saved research for this lead, so there is nothing to redraft from.")
    ask = instruction.strip() or "Write a fresh alternative with a different opening and a different angle."
    state = {
        "lead": lead, "sender": sender, "site_text": "", "facts": facts, "read": read, "draft": {},
        "audit": {"pass": False, "problems": [f"The owner's instruction: {ask}"], "tone_flags": []},
        "redrafts": 0,
    }
    state["draft"] = writer_node(state)["draft"]
    state["audit"] = audit_node(state)["audit"]
    return {"draft": state["draft"], "audit": state["audit"]}


def write_followup(lead: dict, sender: dict) -> dict:
    """Short second email, written from the saved research and the first email. Hard-checked, not LLM-audited."""
    notes = lead.get("persona_notes") or {}
    facts, read = notes.get("facts") or {}, notes.get("read") or {}
    first = (lead.get("name") or "").split()[0] if lead.get("name") else "there"
    system = personas.FOLLOWUP_PROMPT.format(sender_json=_sender_json(sender), first_name=first)
    user = (
        f"FIRST EMAIL SENT:\nSubject: {lead.get('email_subject', '')}\n{lead.get('email_body', '')}\n\n"
        f"VERIFIED FACTS:\n{json.dumps(facts, ensure_ascii=False)}\n\n"
        f"FOUNDER READ:\n{json.dumps(read, ensure_ascii=False)}"
    )
    body = (llm.ask_json(system, user, label="followup").get("body") or "").strip()
    # Same grounding check as the first email: names and numbers must appear in what we know.
    known = (facts, read, _sender_json(sender), first, lead.get("name") or "", lead.get("company") or "",
             lead.get("email_subject") or "", lead.get("email_body") or "")
    return {"body": body, "problems": hard_checks({"subject": "", "body": body}, max_words=70, sources=known)}
