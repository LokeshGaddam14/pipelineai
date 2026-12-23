import httpx

try:
    from backend.core.config import HUNTER_API_KEY
except ModuleNotFoundError:
    from core.config import HUNTER_API_KEY

# Hunter free tier is small (about 25 searches a month). Every call here costs one.
FOUNDER_WORDS = ("founder", "co-founder", "cofounder", "ceo", "chief executive", "cto", "chief technology", "owner", "president")


def _configured() -> bool:
    return bool(HUNTER_API_KEY) and HUNTER_API_KEY != "your_key_here"


def extract_domain(website: str) -> str:
    if not website:
        return ""
    domain = website.replace("https://", "").replace("http://", "").replace("www.", "")
    return domain.split("/")[0].strip()


def find_email(first_name: str, last_name: str, domain: str) -> str:
    """Email for a known person at a domain. Returns '' if not found or confidence is low."""
    if not _configured() or not domain or not first_name:
        return ""
    try:
        r = httpx.get(
            "https://api.hunter.io/v2/email-finder",
            params={"first_name": first_name, "last_name": last_name, "domain": domain},
            headers={"X-API-KEY": HUNTER_API_KEY},  # header, not URL, so the key never shows up in logs
            timeout=10,
        )
        data = (r.json() or {}).get("data") or {}
        email = data.get("email") or ""
        score = data.get("score") or 0
        print(f"  Hunter email-finder: {'found' if email else 'nothing'} (confidence {score}%)")
        return email if score > 50 else ""
    except Exception as e:
        print(f"  Hunter error: {type(e).__name__}")
        return ""


def domain_search(domain: str) -> dict:
    """Find the founder/CEO at a company when we only know the company. Returns {} if none found."""
    if not _configured() or not domain:
        return {}
    try:
        r = httpx.get(
            "https://api.hunter.io/v2/domain-search",
            params={"domain": domain, "limit": 10},
            headers={"X-API-KEY": HUNTER_API_KEY},
            timeout=15,
        )
        emails = ((r.json() or {}).get("data") or {}).get("emails") or []
        best = None
        for e in emails:
            pos = (e.get("position") or "").lower()
            if any(w in pos for w in FOUNDER_WORDS) and e.get("first_name"):
                # prefer higher confidence among founder-ish people
                if best is None or (e.get("confidence") or 0) > (best.get("confidence") or 0):
                    best = e
        if not best:
            return {}
        return {
            "name": f"{best.get('first_name', '')} {best.get('last_name', '')}".strip(),
            "title": best.get("position", ""),
            "email": best.get("value", ""),
            "linkedin": best.get("linkedin") or "",
        }
    except Exception as e:
        print(f"  Hunter domain-search error: {type(e).__name__}")
        return {}


def company_domain(company: str) -> str:
    """Website domain for a company name. A best guess by Hunter: check it before approving. Costs one search."""
    if not _configured() or not company:
        return ""
    try:
        r = httpx.get("https://api.hunter.io/v2/domain-search", params={"company": company, "limit": 1},
                      headers={"X-API-KEY": HUNTER_API_KEY}, timeout=15)
        return ((r.json() or {}).get("data") or {}).get("domain") or ""
    except Exception as e:
        print(f"  Hunter company lookup error: {type(e).__name__}")
        return ""


def verify_email(email: str) -> str:
    """Returns Hunter's verdict: valid | invalid | accept_all | webmail | disposable | unknown, or '' if not checked."""
    if not _configured() or not email:
        return ""
    try:
        r = httpx.get(
            "https://api.hunter.io/v2/email-verifier",
            params={"email": email},
            headers={"X-API-KEY": HUNTER_API_KEY},
            timeout=30,
        )
        return ((r.json() or {}).get("data") or {}).get("status") or ""
    except Exception as e:
        print(f"  Hunter verifier error: {type(e).__name__}")
        return ""
