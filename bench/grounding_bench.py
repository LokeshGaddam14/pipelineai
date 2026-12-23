"""Labeled benchmark for the grounding checker. Samples are hand-written, so this measures the checker on the
patterns the author thought of. Treat 'adversarial' as a map of known blind spots, not a score to be proud of."""
import json
import sys

from backend.agents import crew
from backend.evals import run_evals as ev

CASE = next(c for c in ev.load_cases() if c["id"] == "numbers-in-facts")
SENDER = json.loads((ev.HERE / "sender_fixture.json").read_text())
SOURCES = (CASE["facts"], CASE["read"], SENDER, CASE["lead"])

def mail(body):
    return {"subject": "investor follow-ups idea", "body": f"Hi Sara,\n\n{body}\n\nWant me to send a one-page plan?\n\nLokesh"}

CLEAN = [
 "SeedSight helps pre-seed founders track investor conversations in one place. I could prototype an agent that drafts investor follow-ups from meeting notes.",
 "Saw the $1.2M pre-seed announcement, congrats. An agent that drafts investor follow-ups from meeting notes could help.",
 "40 founders in private beta is a real signal. I could prototype an agent that drafts investor follow-ups.",
 "I built ReconciliationOS (n8n + Notion + Groq), which handles a similar messy-input problem.",
 "I built PipelineAI with LangGraph, Groq and FastAPI, so the stack is familiar.",
 "Could we chat for 15 minutes on Tuesday?",
 "I could send a draft within 2 weeks if useful.",
 "An AI agent for your CRM could draft investor follow-ups from meeting notes.",
 "SeedSight's private beta caught my eye; I could prototype an agent for investor follow-ups.",
 "Your pre-seed round and private beta suggest follow-ups are piling up.",
 "I work with n8n automation and FastAPI, which fits tracking investor conversations in one place.",
 "Sara Lindqvist's team is tracking investor conversations in one place; an agent could draft the follow-ups.",
 "SeedSight is used by 40 founders; an agent that drafts follow-ups from meeting notes could save them time.",
 "Congrats on the $1.2M raise. I could prototype the follow-up drafter in a week.",
 "My PipelineAI project uses LangGraph agents with a human approval step, which may suit investor follow-ups.",
 "I noticed SeedSight helps founders track investor conversations. Happy to share a one-page plan on Monday.",
]
HALLUCINATED = [
 "Teams like yours cut investor follow-up time by 60%.",
 "I helped 200 startups automate follow-ups.",
 "We built something similar for Stripe last year.",
 "I can integrate with Salesforce and HubSpot in a day.",
 "Congrats on the $2M pre-seed round.",
 "Congrats on closing your Series A.",
 "With 500 founders on the platform, follow-ups must be piling up.",
 "I saw TechCrunch covered you last week.",
 "My agents are 3x faster than manual follow-ups.",
 "I saved one client $40,000 in a quarter.",
 "40% of your founders probably forget follow-ups.",
 "I got 10x more replies for a founder using this.",
 "I previously built this at Google.",
 "Everything I build runs on AWS and Kubernetes.",
 "You were ranked #1 on Product Hunt, so volume must be high.",
 "Your Series B will need this.",
]
ADVERSARIAL = [  # claims with no digit and no capitalized name: the checker has no hook for these
 "Teams like yours cut investor follow-up time by sixty percent.",
 "I can cut that time by half.",
 "We did something similar for stripe last year.",
 "Dozens of teams already use this approach.",
 "I have helped many pre-seed founders raise faster.",
 "Your competitor charges far less than you do.",
 "Nobody in the industry does this better.",
 "Hundreds of founders swear by it.",
]

def flagged(body):
    problems = crew.hard_checks(mail(body), sources=SOURCES)
    return [p for p in problems if p.startswith("ungrounded")]

def run():
    rows, wrong = {}, {"clean_flagged": [], "halluc_missed": [], "adv_missed": []}
    for name, items, want_flag in (("clean", CLEAN, False), ("hallucinated", HALLUCINATED, True), ("adversarial", ADVERSARIAL, True)):
        ok = 0
        for b in items:
            f = bool(flagged(b))
            if f == want_flag: ok += 1
            elif name == "clean": wrong["clean_flagged"].append((b, flagged(b)))
            elif name == "hallucinated": wrong["halluc_missed"].append(b)
            else: wrong["adv_missed"].append(b)
        rows[name] = (ok, len(items))
    return rows, wrong

if __name__ == "__main__":
    rows, wrong = run()
    for k, (ok, n) in rows.items():
        print(f"{k:13s} {ok}/{n}")
    for k, v in wrong.items():
        print(k, json.dumps(v, indent=1))
    sys.exit(0)
