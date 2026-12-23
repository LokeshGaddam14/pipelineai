import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
# Pages on a startup site that usually say the most about them
INTERESTING = ("about", "team", "company", "careers", "jobs", "product", "blog", "customers", "pricing", "story")
MAX_EXTRA_PAGES = 3
CHARS_PER_PAGE = 2500


def _normalize(url: str) -> str:
    url = (url or "").strip()
    if url and not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


def _fetch(url: str):
    try:
        r = httpx.get(url, headers=HEADERS, timeout=10, follow_redirects=True)
        if r.status_code >= 400:
            return None
        return BeautifulSoup(r.text, "html.parser")
    except Exception as e:
        print(f"Failed to scrape {url}: {e}")
        return None


def _clean_text(soup: BeautifulSoup) -> str:
    for tag in soup(["script", "style", "nav", "footer", "noscript", "svg"]):
        tag.decompose()
    text = soup.get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", text)[:CHARS_PER_PAGE]


def _find_interesting_links(soup: BeautifulSoup, base: str) -> list[str]:
    host = urlparse(base).netloc
    found = []
    for a in soup.find_all("a", href=True):
        full = urljoin(base, a["href"]).split("#")[0]
        p = urlparse(full)
        if p.netloc != host or full.rstrip("/") == base.rstrip("/"):
            continue
        if any(k in p.path.lower() for k in INTERESTING) and full not in found:
            found.append(full)
    return found[:MAX_EXTRA_PAGES]


def scrape_site(url: str, choose=None) -> str:
    """Homepage plus up to 3 useful inner pages (about, careers, product...). Returns one block of text."""
    url = _normalize(url)
    if not url:
        return ""
    home = _fetch(url)
    if home is None:
        return ""
    # collect links BEFORE the homepage is stripped
    fallback = _find_interesting_links(home, url)
    host = urlparse(url).netloc
    candidates = list(dict.fromkeys(
        full for a in home.find_all("a", href=True)
        if urlparse(full := urljoin(url, a["href"]).split("#")[0]).netloc == host and full.rstrip("/") != url.rstrip("/")
    ))[:40]
    home_text = _clean_text(home)
    chunks = [f"[PAGE: {url}]\n{home_text}"]
    picked = choose(home_text, candidates) if choose and candidates else []
    # only links that really exist on the homepage are allowed; otherwise use the keyword rule
    links = [u for u in dict.fromkeys(picked) if u in candidates][:MAX_EXTRA_PAGES] or fallback
    for link in links:
        soup = _fetch(link)
        if soup is not None:
            chunks.append(f"[PAGE: {link}]\n{_clean_text(soup)}")
    return "\n\n".join(chunks)


# kept so older code that imports it still works
def scrape_website(url: str) -> str:
    return scrape_site(url)
