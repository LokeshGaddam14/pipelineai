from backend.core import config, scraper


def test_only_real_links_reach_the_signature():
    out = config.add_demo_links({"signature": "L", "demos": [{"title": "A", "url": "https://loom.com/x"}, {"title": "B", "url": ""}]})
    assert out["signature"] == "L\nA: https://loom.com/x"


def test_model_cannot_send_the_scraper_off_site(monkeypatch):
    from bs4 import BeautifulSoup
    seen = []

    def fetch(url):
        seen.append(url)
        return BeautifulSoup('<a href="/docs">d</a><a href="https://evil.test/x">e</a>', "html.parser")

    monkeypatch.setattr(scraper, "_fetch", fetch)
    scraper.scrape_site("https://acme.test", choose=lambda text, links: ["https://evil.test/x", "/etc", "https://acme.test/docs"])
    assert seen == ["https://acme.test", "https://acme.test/docs"]
