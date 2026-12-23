import json

import pytest

from backend.core import llm
from backend.evals import run_evals as ev

SENDER = json.loads((ev.HERE / "sender_fixture.json").read_text())
CASES = ev.load_cases()
RICH = next(c for c in CASES if c["id"] == "fintech-reconciliation")
THIN = next(c for c in CASES if c["kind"] == "thin")
GOOD = {"subject": "invoice matching idea", "body": (
    "Hi Aanya,\n\nI noticed LedgerLeaf matches supplier invoices to bank transactions. I could prototype "
    "an agent that flags unmatched bank lines for review in a week.\n\nWant me to send a one-page plan?\n\nLokesh")}
PASS = {"pass": True}


def test_case_file_is_sound():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) >= 10
    assert {c["kind"] for c in CASES} == {"rich", "thin"}
    assert sum(c["kind"] == "thin" for c in CASES) >= 3
    for c in CASES:
        assert {"lead", "facts", "read"} <= set(c) and c["lead"]["name"] and c["lead"]["company"]


def test_a_grounded_email_passes_every_gate():
    r = ev.score_case(RICH, SENDER, GOOD, PASS)
    assert r["gates_passed"] and r["passes"]["one_question"] and r["problems"] == []


@pytest.mark.parametrize("body,gate", [
    ("Hi Aanya,\n\nLedgerLeaf matches invoices. Teams like yours cut close time by 60%.\n\nWant a plan?\n\nLokesh", "grounded"),
    ("Hi Aanya,\n\nWe did this for Stripe and it worked.\n\nWant a plan?\n\nLokesh", "grounded"),
    ("Hi Aanya, I hope this finds you well. LedgerLeaf matches invoices.\n\nWant a plan?\n\nLokesh", "banned_free"),
    ("Hi Aanya,\n\nI'm looking for a job and love LedgerLeaf.\n\nWant to talk?\n\nLokesh", "no_job_ask"),
    ("Hi Aanya, " + "LedgerLeaf matches invoices. " * 40 + "Want a plan?", "within_length"),
    ("", "has_body"),
])
def test_each_failure_mode_is_caught_by_its_own_gate(body, gate):
    r = ev.score_case(RICH, SENDER, {"subject": "idea", "body": body}, PASS)
    assert r["passes"][gate] is False and r["gates_passed"] is False


def test_thin_cases_must_not_pad():
    long_but_grounded = {"subject": "idea", "body": "Hi Ravi,\n\n" + "Quillstack is building tools for writers. " * 14 + "\n\nWant a plan?\n\nLokesh"}
    assert ev.score_case(THIN, SENDER, long_but_grounded, PASS)["passes"]["thin_restraint"] is False
    short = {"subject": "idea", "body": "Hi Ravi,\n\nQuillstack is building tools for writers.\n\nWant a plan?\n\nLokesh"}
    assert ev.score_case(THIN, SENDER, short, PASS)["passes"]["thin_restraint"] is True


def test_aggregate_math():
    good = ev.score_case(RICH, SENDER, GOOD, PASS)
    bad = ev.score_case(RICH, SENDER, {"subject": "x", "body": "Hi Aanya, we cut costs 60%. Want a plan?"}, PASS)
    m = ev.aggregate([good, bad])
    assert m["deterministic_pass_rate"] == 0.5 and m["grounded_rate"] == 0.5 and m["thin_restraint_rate"] is None


def test_offline_run_covers_all_cases_and_writes_reports(tmp_path):
    assert ev.main(["--offline", "--out", str(tmp_path)]) == 0
    report = json.loads(next(tmp_path.glob("offline-*.json")).read_text())
    assert report["n_cases"] == len(CASES) and report["metrics"]["deterministic_pass_rate"] == 1.0
    assert report["offline"] is True and len(report["prompt_version"]) == 8
    assert "OFFLINE STUB" in next(tmp_path.glob("offline-*.md")).read_text()


def test_a_hallucinating_writer_is_caught_even_when_the_model_audit_approves(monkeypatch):
    """The point of deterministic gates: the LLM judge says pass, the rules still catch the invented claims."""
    def liar(system, user, retries=2, label=""):
        if system.startswith("You are the Auditor fact-checking"):
            return {"pass": True, "problems": [], "tone_flags": []}
        return {"subject": "big idea", "body": "Hi there,\n\nWe cut costs by 60% for Stripe. Want a plan?\n\nLokesh"}
    monkeypatch.setattr(llm, "ask_json", liar)
    report = ev.run(offline=False, sender=SENDER, cases=CASES)
    assert report["metrics"]["grounded_rate"] == 0.0 and report["metrics"]["deterministic_pass_rate"] == 0.0


def test_regression_gate(tmp_path):
    baseline = {"metrics": {"deterministic_pass_rate": 1.0, "grounded_rate": 1.0, "banned_free_rate": 1.0, "no_job_ask_rate": 1.0}}
    worse = {"metrics": {"deterministic_pass_rate": 0.5, "grounded_rate": 0.9, "banned_free_rate": 1.0, "no_job_ask_rate": 1.0}}
    assert ev.compare(worse, baseline, max_drop=0.1) == ["deterministic_pass_rate: 1.0 -> 0.5"]
    assert ev.compare(baseline, baseline, max_drop=0.0) == []


def test_cli_exits_1_on_regression(tmp_path, monkeypatch):
    baseline = tmp_path / "base.json"
    baseline.write_text(json.dumps({"metrics": {"deterministic_pass_rate": 1.0, "grounded_rate": 1.0, "banned_free_rate": 1.0, "no_job_ask_rate": 1.0}}))
    monkeypatch.setattr(ev, "run", lambda offline, sender, cases: {
        "prompt_version": "abcd1234", "model": "x", "offline": True, "timestamp": "t", "duration_s": 0, "n_cases": 1,
        "metrics": {"deterministic_pass_rate": 0.0, "grounded_rate": 0.0, "banned_free_rate": 1.0, "no_job_ask_rate": 1.0},
        "llm_usage": {}, "cases": []})
    assert ev.main(["--offline", "--out", str(tmp_path), "--baseline", str(baseline)]) == 1
