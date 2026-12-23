import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

try:
    from backend.agents.crew import run_crew
    from backend.agents.discovery_agent import discover_leads
    from backend.core.config import DEFAULT_ICP, HUBSPOT_API_KEY, load_sender_profile
    from backend.core import metrics
    from backend.core.scoring import rank_leads
    from backend.core.database import save_lead
    from backend.integrations import hunter
except ModuleNotFoundError:
    from agents.crew import run_crew
    from agents.discovery_agent import discover_leads
    from core.config import DEFAULT_ICP, HUBSPOT_API_KEY, load_sender_profile
    from core import metrics
    from core.scoring import rank_leads
    from core.database import save_lead
    from integrations import hunter


def resolve_contact(lead: dict) -> dict:
    """Fill in founder name / email using Hunter when missing. Costs Hunter credits, so only when needed."""
    domain = lead.get("domain") or hunter.extract_domain(lead.get("website", ""))
    if not lead.get("name"):
        found = hunter.domain_search(domain)
        for k, v in found.items():
            if v and not lead.get(k):
                lead[k] = v
    elif not lead.get("email"):
        parts = lead["name"].split()
        lead["email"] = hunter.find_email(parts[0], parts[-1] if len(parts) > 1 else "", domain)
    return lead


def _sync_hubspot(lead: dict) -> None:
    """Optional. Only runs if HUBSPOT_API_KEY is set. A HubSpot failure never blocks the lead."""
    if not HUBSPOT_API_KEY:
        return
    try:
        try:
            from backend.integrations.hubspot import create_contact, log_email_activity
        except ModuleNotFoundError:
            from integrations.hubspot import create_contact, log_email_activity
        contact_id = create_contact(lead)
        if contact_id:
            log_email_activity(contact_id, lead)
            lead["contact_id"] = contact_id
    except Exception as e:
        print(f"  HubSpot skipped: {type(e).__name__}")


def process_lead(lead: dict, sender: dict) -> dict:
    """One lead through the whole crew. Always returns a dict with a status, never raises."""
    try:
        lead = resolve_contact(lead)

        if not lead.get("name"):
            return {**lead, "status": "needs_contact",
                    "notes": "Could not find a founder name. Add name and email by hand, then redraft."}

        result = run_crew(lead, sender)

        if not result["scraped"]:
            result["status"] = "error"
            result["notes"] = "Could not read the company website."
        elif not result.get("research_ok"):
            result["status"] = "error"
            result["notes"] = "The research step found nothing usable on the website, so no email was written."
        elif not result["crew_ok"]:
            result["status"] = "error"
            result["notes"] = "The model returned no usable email."
        elif not result["audit_pass"]:
            result["status"] = "needs_review"
            audit = result["persona_notes"].get("audit", {})
            result["notes"] = "Fact-check flagged: " + "; ".join((audit.get("problems") or []) + (audit.get("tone_flags") or []))
        elif not result.get("email"):
            result["status"] = "needs_email"
            result["notes"] = "Draft is fine but no email address was found."
        else:
            result["status"] = "drafted"

        if result["status"] in ("drafted", "needs_review"):
            _sync_hubspot(result)
        return result
    except Exception as e:
        print(f"  Error processing {lead.get('company')}: {e}")
        return {**lead, "status": "error", "notes": f"{type(e).__name__}: {e}"}


FAILED_STATUSES = {"error"}


def run_pipeline(icp: dict = None, max_leads: int = 5, on_progress=None) -> list[dict]:
    """
    discover -> find founder/email (Hunter) -> crew (scrape, research, analysis, writing, audit) -> save.
    Nothing is sent. Every lead lands in the database for you to review and approve.
    """
    icp = icp or DEFAULT_ICP
    sender = load_sender_profile()
    print(f"\nPIPELINEAI RUN | source={icp.get('source')} | max_leads={max_leads}")

    keywords = icp.get("keywords") or DEFAULT_ICP["keywords"]
    leads = rank_leads(discover_leads(icp), keywords, max_leads, sender.get("skills", []))
    if on_progress:
        on_progress(total=len(leads))
    results = []

    for i, lead in enumerate(leads, 1):
        print(f"--- Lead {i}/{len(leads)}: {lead.get('company')} ---")
        lead.setdefault("source", icp.get("source", ""))
        result = process_lead(lead, sender)
        metrics.LEADS.labels(result["status"]).inc()
        if result.get("score_reasons"):
            why = f"Score {result['score']}: {'; '.join(result['score_reasons'])}."
            result["notes"] = f"{why} {result.get('notes', '')}".strip()
        saved_id = save_lead(result)
        if not saved_id:
            result["status"] = "error"
        result["id"] = saved_id
        results.append(result)
        print(f"  -> {result['status']}")
        if on_progress:
            ok = len([r for r in results if r["status"] not in FAILED_STATUSES])
            on_progress(successful=ok, failed=len(results) - ok)
        time.sleep(1)  # be gentle with Groq / target sites

    print(f"RUN COMPLETE: {len(results)} processed")
    return results
