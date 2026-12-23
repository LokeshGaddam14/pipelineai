"""
Lead sources besides Apollo.

hn_hiring : companies posting in the latest Hacker News 'Who is hiring?' thread (free, no key).
            A company hiring for AI/engineering roles has a real, current need. HN gives the
            company and website, not the founder. Hunter finds the founder afterwards.
csv       : you paste a list (from YC directory, Product Hunt, X, your own research).
            This is the most reliable source because you choose the companies.
"""
import csv
import io
import re
from xml.etree import ElementTree

import httpx

HN_API = "https://hn.algolia.com/api/v1"
JOB_BOARD_HOSTS = (
    "ycombinator.com", "lever.co", "greenhouse.io", "ashbyhq.com", "workable.com", "linkedin.com",
    "wellfound.com", "angel.co", "notion.site", "docs.google.com", "twitter.com", "x.com",
    "github.com", "bamboohr.com", "smartrecruiters.com", "jobs.", "careers.", "apply.",
)
URL_RE = re.compile(r"https?://[^\s<>\"')]+")


def _clean_company(raw: str) -> str:
    name = re.sub(r"\(.*?\)", "", raw)          # drop "(YC S24)"
    name = re.sub(r"<[^>]+>", "", name)         # drop html
    return name.strip(" -–—:|")[:80]


def parse_hn_comment(html: str) -> dict | None:
    """First line of a hiring comment is usually: Company | Role | Location | ... Returns None if unusable."""
    if not html:
        return None
    text = re.sub(r"<a [^>]*href=\"([^\"]+)\"[^>]*>.*?</a>", r" \1 ", html)
    text = re.sub(r"<p>|<br\s*/?>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&#x2F;", "/").replace("&amp;", "&").replace("&#x27;", "'")
    first_line = text.strip().split("\n")[0]
    parts = [p.strip() for p in first_line.split("|")]
    if len(parts) < 2:
        return None
    company = _clean_company(parts[0])
    if not company or len(company) < 2 or URL_RE.search(company):
        return None
    site = ""
    for u in URL_RE.findall(text):
        u = u.rstrip(".,);")
        if not any(h in u.lower() for h in JOB_BOARD_HOSTS):
            site = u
            break
    if not site:
        return None
    return {"company": company, "website": site, "role_hint": parts[1][:80], "name": "", "title": "", "email": "", "linkedin": ""}


def hn_hiring_leads(keywords: list[str], limit: int = 40) -> list[dict]:
    """Latest 'Who is hiring?' thread, filtered by your keywords (e.g. 'AI', 'agent')."""
    try:
        r = httpx.get(
            f"{HN_API}/search_by_date",
            params={"query": "Ask HN: Who is hiring?", "tags": "story,author_whoishiring", "hitsPerPage": 5},
            timeout=15,
        )
        stories = [h for h in r.json().get("hits", []) if "who is hiring" in (h.get("title") or "").lower()]
        if not stories:
            print("HN: no hiring thread found")
            return []
        thread_id = stories[0]["objectID"]
        leads, seen = [], set()
        for kw in (keywords or ["AI"]):
            c = httpx.get(
                f"{HN_API}/search",
                params={"query": kw, "tags": f"comment,story_{thread_id}", "hitsPerPage": 100},
                timeout=20,
            )
            for hit in c.json().get("hits", []):
                lead = parse_hn_comment(hit.get("comment_text", ""))
                if lead and lead["company"].lower() not in seen:
                    seen.add(lead["company"].lower())
                    lead["source"] = "hn_hiring"
                    leads.append(lead)
        print(f"HN: {len(leads)} companies from thread {thread_id}")
        return leads[:limit]
    except Exception as e:
        print(f"HN source error: {type(e).__name__}: {e}")
        return []


FUNDING_QUERIES = ('"raises" "pre-seed" startup India when:60d', '"raises" "pre-seed" AI startup when:30d')
FUNDING_RE = re.compile(r"^(.+?)\s+(?:raises|raised|secures|bags|lands|closes)\b.*\bpre[- ]?seed\b", re.I)


def parse_funding_headline(title: str) -> str:
    """Company name from 'Acme raises $500K in pre-seed round - Publisher'. Returns '' if unsure."""
    m = FUNDING_RE.match((title or "").rsplit(" - ", 1)[0].strip())
    if not m:
        return ""
    name = re.split(r"\b(?:startup|platform|firm|company)\s+", m.group(1), flags=re.I)[-1].strip(" ,:'\"")
    return name if 1 < len(name) <= 40 and len(name.split()) <= 4 else ""


def funding_news_companies(limit: int = 20) -> list[dict]:
    """Recently announced pre-seed rounds, from Google News RSS."""
    found, seen = [], set()
    for q in FUNDING_QUERIES:
        try:
            r = httpx.get("https://news.google.com/rss/search",
                          params={"q": q, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}, timeout=20)
            for item in ElementTree.fromstring(r.content).iter("item"):
                name = parse_funding_headline(item.findtext("title", ""))
                if name and name.lower() not in seen:
                    seen.add(name.lower())
                    found.append({"company": name, "news_url": item.findtext("link", "")})
        except Exception as e:
            print(f"Funding news error: {type(e).__name__}: {e}")
    return found[:limit]


CSV_COLUMNS = ("name", "title", "company", "email", "website", "linkedin")


def csv_leads(csv_text: str) -> list[dict]:
    """Header row required. Only 'company' and 'website' are mandatory per row; the rest is optional."""
    leads = []
    reader = csv.DictReader(io.StringIO((csv_text or "").lstrip("\ufeff").strip()))
    for row in reader:
        # csv.DictReader files surplus fields (e.g. a trailing comma) under the key None as a list: ignore them.
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if isinstance(k, str) and not isinstance(v, list)}
        lead = {c: row.get(c, "") for c in CSV_COLUMNS}
        if lead["company"] and lead["website"]:
            lead["source"] = "csv"
            leads.append(lead)
    return leads
