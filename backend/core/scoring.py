"""Rule-based fit score, run before any Hunter credit or draft is spent. Every point has a reason."""
import re
from datetime import date

try:
    from backend.core.scraper import scrape_site
except ModuleNotFoundError:
    from core.scraper import scrape_site

MIN_SCORE = 40
MAX_TEAM = 10
TEAM_RE = re.compile(r"\b(?:team of|we(?:'re| are) a team of)\s+(\d{1,4})\b|\b(\d{1,4})\s+(?:employees|team members)\b", re.I)
ROLE_RE = re.compile(r"\b((?:AI|ML|GenAI|backend|software|data)\s+(?:engineer|developer|analyst|intern))\b", re.I)
HIRING_RE = re.compile(r"\b(we'?re hiring|we are hiring|open (roles|positions)|join (our|the) team|intern(ship)?s?)\b", re.I)


def score_lead(lead: dict, keywords: list[str], text: str, skills: list[str] = ()) -> tuple[int, list[str]]:
    """0-100. Team size and ability to pay are NOT checked: confirm those yourself."""
    if not text.strip():
        return 0, ["website could not be read"]
    squash = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    body = re.sub(r"\[PAGE: [^\]]*\]", " ", text)
    if lead.get("source") != "csv" and squash(lead.get("company")) not in squash(body):
        return 0, ["company name not found on the site (possibly the wrong website)"]
    team = TEAM_RE.search(body)
    size = int(team.group(1) or team.group(2)) if team else None
    if size and size > MAX_TEAM:
        return 0, [f"site says team of {size}"]
    score, reasons = 20, ["website works", f"team of {size}" if size else "team size UNKNOWN"]
    year = date.today().year
    if not re.search(rf"\b({year - 1}|{year})\b", body):
        reasons.append("recent activity UNKNOWN")
    mine = [s for s in skills if re.search(rf"\b{re.escape(s.split(' (')[0].split()[0])}\b", body, re.I)]
    if mine:
        score += min(len(mine) * 5, 15)
        reasons.append("your skills: " + ", ".join(mine))
    if role := ROLE_RE.search(body):
        score += 10
        reasons.append(f"mentions role: {role.group(1)}")
    reasons.append("funded, may be able to pay" if lead.get("source") == "funding_news" else "ability to pay UNKNOWN")
    hits = [k for k in keywords if re.search(rf"\b{re.escape(k)}\b", text, re.I)]
    if hits:
        score += min(len(hits) * 10, 30)
        reasons.append("matches " + ", ".join(hits))
    if HIRING_RE.search(text):
        score += 30
        reasons.append("site mentions hiring or interns")
    if lead.get("source") in ("funding_news", "hn_hiring"):
        score += 20
        reasons.append(f"signal from {lead['source']}")
    return score, reasons


def rank_leads(leads: list[dict], keywords: list[str], limit: int, skills: list[str] = ()) -> list[dict]:
    """Best leads first; weak ones are skipped and the reason is printed."""
    kept = []
    for lead in leads:
        score, reasons = score_lead(lead, keywords, scrape_site(lead.get("website", "")), skills)
        print(f"  {score:>3} {lead.get('company')}: {'; '.join(reasons)}")
        if score >= MIN_SCORE or lead.get("source") == "csv":  # your own picks are ranked, never dropped
            kept.append({**lead, "score": score, "score_reasons": reasons})
    return sorted(kept, key=lambda x: -x["score"])[:limit]
