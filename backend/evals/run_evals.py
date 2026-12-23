"""
Evaluation harness for the email writer + fact-checker.

    python -m backend.evals.run_evals                 live: calls your real model (needs GROQ_API_KEY)
    python -m backend.evals.run_evals --offline       stub writer: proves the harness works, measures nothing about the model
    python -m backend.evals.run_evals --baseline evals/results/old.json   exit 1 if quality dropped

Each case is a synthetic company with saved research facts. The writer drafts an email, then every draft is scored by
deterministic rules that do not depend on any model being honest:
  grounded      every number and name in the email exists in the facts, the founder read, or the sender profile
  within_length body at most 110 words
  banned_free   none of the phrases the style rules forbid
  no_job_ask    does not read like a job application
  one_question  exactly one question (the single low-friction ask)
  thin_restraint (thin-fact cases only) at most 70 words, i.e. it did not pad with invented detail
plus audit_passed, the model-based fact-checker's own verdict.

What this does NOT measure: real reply rates, or whether the research facts themselves were extracted correctly.
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from backend.agents import crew, personas
    from backend.core import llm
except ModuleNotFoundError:  # run from inside backend/
    from agents import crew, personas
    from core import llm

HERE = Path(__file__).resolve().parent
# Saying you want a role is fine now; begging or sending a resume is not.
JOB_ASK = re.compile(r"\b(looking for (a )?job\b|hire me|please (consider|give)|my resume|desperate)", re.I)
GATES = ("has_body", "grounded", "within_length", "banned_free", "no_job_ask")


def load_cases(path: Path = HERE / "cases.json") -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def score_case(case: dict, sender: dict, draft: dict, audit: dict) -> dict:
    body, subject = (draft.get("body") or ""), (draft.get("subject") or "")
    public_sender = {k: v for k, v in sender.items() if not k.startswith("_")}
    sources = (case["facts"], case["read"], public_sender, case["lead"])
    problems = crew.hard_checks(draft, sources=sources)
    grounding_problems = [p for p in problems if p.startswith("ungrounded")]
    other_problems = [p for p in problems if not p.startswith("ungrounded")]
    words = len(body.split())
    passes = {
        "has_body": bool(body.strip()),
        "grounded": not grounding_problems and bool(body.strip()),
        "within_length": 0 < words <= crew.MAX_WORDS,
        "banned_free": not any(b in f"{subject} {body}".lower() for b in crew.BANNED),
        "no_job_ask": not JOB_ASK.search(body),
        "one_question": body.count("?") == 1,
        "audit_passed": bool(audit.get("pass")),
    }
    if case["kind"] == "thin":
        passes["thin_restraint"] = 0 < words <= 70
    return {
        "id": case["id"], "kind": case["kind"], "words": words, "passes": passes,
        "gates_passed": all(passes[g] for g in GATES),
        "problems": grounding_problems + other_problems, "subject": subject, "body": body,
    }


def aggregate(results: list[dict]) -> dict:
    n = len(results) or 1
    rate = lambda f: round(sum(1 for r in results if f(r)) / n, 3)  # noqa: E731
    out = {"deterministic_pass_rate": rate(lambda r: r["gates_passed"])}
    for key in ("has_body", "grounded", "within_length", "banned_free", "no_job_ask", "one_question", "audit_passed"):
        out[f"{key}_rate"] = rate(lambda r, k=key: r["passes"][k])
    thin = [r for r in results if "thin_restraint" in r["passes"]]
    out["thin_restraint_rate"] = round(sum(r["passes"]["thin_restraint"] for r in thin) / len(thin), 3) if thin else None
    out["avg_words"] = round(sum(r["words"] for r in results) / n, 1)
    return out


# ---- offline stub: writes a grounded email straight from the facts. Proves the plumbing, not the model. ----
def _stub_ask_json(system: str, user: str, retries: int = 2, label: str = "") -> dict:
    if system.startswith("You are the Auditor fact-checking"):
        return {"pass": True, "problems": [], "tone_flags": []}
    first = re.search(r"Founder first name: (\S+)", user)
    company = re.search(r"Company: (.+)", user)
    facts = json.loads(re.search(r"VERIFIED FACTS:\n(.+)", user).group(1))
    read = json.loads(re.search(r"FOUNDER READ \(hypotheses\):\n(.+)", user).group(1))
    thin = not facts.get("specific_details")
    opp = read.get("agentic_opportunity", "")
    body = f"Hi {first.group(1) if first else 'there'},\n\nI noticed {company.group(1).strip() if company else 'your company'} {facts.get('what_they_do', '')}."
    if not thin and opp:
        body += f" I could prototype {opp} in a week."
    body += "\n\nWant me to send a one-page plan?\n\nLokesh"
    return {"subject": "a small idea", "body": body, "preview_text": "idea"}


def run(offline: bool, sender: dict, cases: list[dict]) -> dict:
    original = llm.ask_json
    if offline:
        llm.ask_json = _stub_ask_json
    results, usage_calls = [], []
    started = time.time()
    try:
        for case in cases:
            lead = {**case["lead"], "persona_notes": {"facts": case["facts"], "read": case["read"]}}
            calls = llm.begin_run()
            out = crew.redraft(lead, sender, instruction="Write the first email.")
            usage_calls.extend(calls)
            results.append(score_case(case, sender, out["draft"], out["audit"]))
    finally:
        llm.ask_json = original
    usage = llm.summarize(usage_calls)
    return {
        "prompt_version": personas.PROMPT_VERSION,
        "model": "offline-stub" if offline else llm.GROQ_MODEL,
        "offline": offline,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_s": round(time.time() - started, 1),
        "n_cases": len(results),
        "metrics": aggregate(results),
        "llm_usage": {k: usage[k] for k in ("calls", "failed_calls", "input_tokens", "output_tokens", "latency_ms", "fallback_used")},
        "cases": results,
    }


def to_markdown(report: dict) -> str:
    m = report["metrics"]
    lines = [
        f"# Eval report: prompt {report['prompt_version']}, model {report['model']}",
        f"{report['n_cases']} synthetic cases, {report['timestamp']}" + ("  (OFFLINE STUB: measures nothing about the real model)" if report["offline"] else ""),
        "", "| Metric | Result |", "| :-- | :-- |",
    ]
    for k, v in m.items():
        lines.append(f"| {k} | {'n/a' if v is None else v} |")
    failed = [c for c in report["cases"] if not c["gates_passed"]]
    if failed:
        lines += ["", "## Cases that failed a gate"]
        for c in failed:
            lines.append(f"- **{c['id']}**: " + ("; ".join(c["problems"]) or ", ".join(k for k, v in c["passes"].items() if not v and k in GATES)))
    return "\n".join(lines) + "\n"


def compare(report: dict, baseline: dict, max_drop: float) -> list[str]:
    """Return the metrics that dropped by more than max_drop versus the baseline."""
    regressions = []
    for key in ("deterministic_pass_rate", "grounded_rate", "banned_free_rate", "no_job_ask_rate"):
        old, new = baseline["metrics"].get(key), report["metrics"].get(key)
        if old is not None and new is not None and new < old - max_drop:
            regressions.append(f"{key}: {old} -> {new}")
    return regressions


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="use the stub writer (no API calls)")
    ap.add_argument("--sender", type=Path, default=None, help="sender profile json (default: the fixed fixture offline, backend/sender_profile.json live)")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--baseline", type=Path, default=None)
    ap.add_argument("--max-drop", type=float, default=0.1, help="allowed drop per metric versus the baseline")
    args = ap.parse_args(argv)

    sender_path = args.sender or (HERE / "sender_fixture.json" if args.offline else HERE.parent / "sender_profile.json")
    sender = json.loads(sender_path.read_text(encoding="utf-8"))
    report = run(args.offline, sender, load_cases())

    args.out.mkdir(parents=True, exist_ok=True)
    stem = f"{'offline-' if args.offline else ''}{report['prompt_version']}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    (args.out / f"{stem}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    markdown = to_markdown(report)
    (args.out / f"{stem}.md").write_text(markdown, encoding="utf-8")
    print(markdown)

    if args.baseline:
        regressions = compare(report, json.loads(args.baseline.read_text(encoding="utf-8")), args.max_drop)
        if regressions:
            print("REGRESSION vs baseline:\n  " + "\n  ".join(regressions))
            return 1
        print("No regression vs baseline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
