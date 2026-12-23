from apify_client import ApifyClient
import random
import urllib.parse

try:
    from backend.agents import sources
    from backend.core.config import APIFY_API_KEY
    from backend.core.database import get_all_leads
    from backend.integrations import hunter
except ModuleNotFoundError:
    from agents import sources
    from core.config import APIFY_API_KEY
    from core.database import get_all_leads
    from integrations import hunter

_client = None


def _apify():
    global _client
    if _client is None:
        _client = ApifyClient(APIFY_API_KEY)
    return _client

# Industry → Apollo tag IDs and relevant title pools
INDUSTRY_CONFIG = {
    "Pre-seed founders": {
        "apollo_keywords": ["Startup", "Artificial Intelligence", "SaaS"],
        "titles": ["Founder", "Co-Founder", "CEO", "CTO", "Co-founder & CEO", "Founder & CEO"],
        "employee_ranges": ["1%2C10", "1%2C20", "11%2C20"],
    },
    "SaaS": {
        "apollo_keywords": ["SaaS", "B2B Software", "Cloud Software"],
        "titles": [
            "Head of Growth", "VP of Sales", "Chief Revenue Officer",
            "Director of Revenue Operations", "Head of Marketing",
            "VP of Marketing", "Founder", "CEO", "Director of Sales",
            "Growth Lead", "Head of Sales", "Sales Director"
        ]
    },
    "Fintech": {
        "apollo_keywords": ["Fintech", "Financial Technology", "Payments"],
        "titles": [
            "Chief Financial Officer", "Head of Payments", "VP of Finance",
            "Director of Partnerships", "Head of Business Development",
            "Founder", "CEO", "COO", "VP of Operations", "Head of Product"
        ]
    },
    "AI / Developer Tools": {
        "apollo_keywords": ["Artificial Intelligence", "Machine Learning", "Developer Tools"],
        "titles": [
            "Head of Developer Relations", "VP of Engineering", "CTO",
            "Founder", "CEO", "Head of Product", "VP of Product",
            "Director of Engineering", "Head of AI", "Principal Engineer"
        ]
    },
    "HealthTech": {
        "apollo_keywords": ["Healthcare", "Health Technology", "MedTech"],
        "titles": [
            "Chief Medical Officer", "Head of Clinical Operations", "CEO",
            "Founder", "VP of Healthcare", "Director of Patient Experience",
            "Head of Growth", "VP of Sales", "Head of Partnerships"
        ]
    },
    "E-commerce": {
        "apollo_keywords": ["E-commerce", "Retail Technology", "DTC"],
        "titles": [
            "Head of E-commerce", "Director of Digital", "VP of Marketing",
            "Founder", "CEO", "Head of Growth", "VP of Revenue",
            "Director of Customer Experience", "Head of Merchandising"
        ]
    },
    "Cybersecurity": {
        "apollo_keywords": ["Cybersecurity", "Information Security", "Cloud Security"],
        "titles": [
            "Chief Information Security Officer", "CISO", "Head of Security",
            "VP of Engineering", "Founder", "CEO", "CTO",
            "Director of Security Operations", "Head of Compliance"
        ]
    }
}


def build_apollo_url(industry: str, existing_companies: set) -> str:
    """
    Constructs a fresh Apollo search URL using industry-specific titles
    and randomized pagination to maximize lead variety per run.
    """
    config = INDUSTRY_CONFIG.get(industry, INDUSTRY_CONFIG["SaaS"])
    all_titles = config["titles"]

    # Each run picks 3-4 different titles from the pool for variety
    num_titles = random.randint(3, 4)
    selected_titles = random.sample(all_titles, min(num_titles, len(all_titles)))

    # Randomize page to get fresh results from Apollo's index
    page = random.randint(1, 5)

    # Randomize sort field
    sort_by = random.choice(["recommendations_score", "updated_at", "created_at"])

    titles_query = "&".join([
        f"personTitles[]={urllib.parse.quote(t)}" for t in selected_titles
    ])

    # Employee range: focus on 20-500 (growth-stage companies)
    emp_range = random.choice(config.get("employee_ranges") or [
        "20%2C100",
        "51%2C200",
        "100%2C500",
        "20%2C500"
    ])

    url = (
        f"https://app.apollo.io/#/people"
        f"?sortByField={sort_by}"
        f"&sortAscending=false"
        f"&page={page}"
        f"&prospectedByCurrentTeam[]=no"
        f"&{titles_query}"
        f"&organizationNumEmployeesRanges[]={emp_range}"
    )

    print(f"Apollo search: page={page}, sort={sort_by}, titles={', '.join(selected_titles)}")
    return url


EXCLUDED_COMPANIES = {
    "microsoft", "google", "apple", "amazon", "meta", "tesla",
    "netflix", "uber", "airbnb", "salesforce", "oracle", "ibm",
    "gates foundation", "deloitte", "mckinsey", "accenture"
}


def _domain(website: str) -> str:
    return (website or "").lower().replace("https://", "").replace("http://", "").replace("www.", "").split("/")[0]


def apollo_leads(icp: dict) -> list[dict]:
    """Apollo people search through an Apify actor. Third-party actor: it can break or change any time."""
    if not APIFY_API_KEY:
        print("APIFY_API_KEY missing, skipping Apollo source")
        return []
    industry = icp.get("industry", "Pre-seed founders")
    search_url = build_apollo_url(industry, set())
    items = []
    try:
        print("Calling Apollo scraper via Apify...")
        run = _apify().actor("coladeu/apollo-people-leads-scraper").call(run_input={"searchUrl": search_url, "maxItems": 20})
        dataset_id = (
            getattr(run, "default_dataset_id", None)
            or (run.get("defaultDatasetId") if isinstance(run, dict) else None)
        )
        if dataset_id:
            items = list(_apify().dataset(dataset_id).iterate_items())
            print(f"Apollo returned {len(items)} raw results")
    except Exception as e:
        print(f"Apollo scraper error: {e}")

    leads = []
    for item in items:
        org = item.get("organization") or {}
        email = item.get("email", "") or ""
        if "email_not_unlocked" in str(email):
            email = ""
        leads.append({
            "name": (item.get("name") or "").strip(),
            "title": item.get("title", ""),
            "company": (org.get("name") or item.get("organization_name") or "").strip(),
            "email": email,
            "website": org.get("website_url") or item.get("organization_website_url", ""),
            "linkedin": item.get("linkedin_url", ""),
            "source": "apollo",
        })
    return leads


def funding_leads(limit: int = 8) -> list[dict]:
    """Funded companies not contacted yet, with a website looked up through Hunter (capped to save credits)."""
    known = {(s.get("company") or "").strip().lower() for s in get_all_leads()}
    fresh = [c for c in sources.funding_news_companies() if c["company"].lower() not in known][:limit]
    leads = []
    for c in fresh:
        domain = hunter.company_domain(c["company"])
        print(f"  funded: {c['company']} -> {domain or 'no website found'} | {c['news_url']}")
        if domain:
            leads.append({"company": c["company"], "website": f"https://{domain}", "name": "", "title": "",
                          "email": "", "linkedin": "", "source": "funding_news"})
    return leads


def discover_leads(icp: dict, exclude_existing: bool = True) -> list[dict]:
    """
    Get candidate leads from the chosen source, then drop anything we already have.
    One contact per company: emailing two founders at the same startup reads as spam.
    """
    source = icp.get("source", "apollo")
    print(f"\n=== DISCOVERY AGENT (source: {source}) ===")

    if source == "csv":
        raw = sources.csv_leads(icp.get("csv_text", ""))
    elif source == "hn_hiring":
        raw = sources.hn_hiring_leads(icp.get("keywords") or ["AI"])
    elif source == "funding_news":
        raw = funding_leads()
    else:
        raw = apollo_leads(icp)

    existing_companies, existing_emails, existing_domains = set(), set(), set()
    if exclude_existing:
        try:
            for s in get_all_leads():
                if s.get("company"):
                    existing_companies.add(s["company"].strip().lower())
                if s.get("email"):
                    existing_emails.add(s["email"].strip().lower())
                if s.get("domain"):
                    existing_domains.add(s["domain"])
            print(f"Dedup: {len(existing_companies)} companies already in database")
        except Exception as e:
            print(f"Dedup warning: {e}")

    leads, seen = [], set()
    for lead in raw:
        company = (lead.get("company") or "").strip()
        website = lead.get("website") or ""
        if not company or not website:
            continue
        key = company.lower()
        dom = _domain(website)
        if key in EXCLUDED_COMPANIES:
            continue
        if key in existing_companies or key in seen or dom in existing_domains:
            print(f"  skip (already have): {company}")
            continue
        if lead.get("email") and lead["email"].lower() in existing_emails:
            continue
        seen.add(key)
        lead["domain"] = dom
        leads.append(lead)
        print(f"  new: {lead.get('name') or '(founder unknown)'} @ {company}")

    print(f"Result: {len(leads)} fresh leads")
    return leads
