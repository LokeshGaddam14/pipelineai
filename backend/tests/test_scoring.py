from backend.core.scoring import MIN_SCORE, score_lead


def test_strong_lead_beats_weak_one():
    strong, why = score_lead({"source": "funding_news"}, ["AI", "agents"], "AI agents. We're hiring interns.")
    weak, _ = score_lead({"source": "csv"}, ["AI"], "We sell chairs.")
    assert strong >= MIN_SCORE > weak and why


def test_unreadable_site_scores_zero():
    assert score_lead({}, ["AI"], "")[0] == 0


def test_rejects_wrong_site_and_big_team():
    lead = {"source": "funding_news", "company": "Acme"}
    assert score_lead(lead, ["AI"], "Some other business doing AI")[0] == 0
    assert score_lead(lead, ["AI"], "Acme AI. We are a team of 40")[0] == 0
