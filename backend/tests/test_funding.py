from backend.agents.sources import parse_funding_headline as p


def test_reads_company_name():
    assert p("Acme raises $500K in pre-seed round - Inc42") == "Acme"
    assert p("AI startup Nimbus secures pre-seed funding - Entrackr") == "Nimbus"


def test_skips_unclear_headlines():
    assert p("Acme raises $5M Series A - Inc42") == ""
    assert p("Why pre-seed rounds are shrinking") == ""
