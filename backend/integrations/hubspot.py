import httpx
from datetime import datetime, timezone

try:
    from backend.core.config import HUBSPOT_API_KEY
except ModuleNotFoundError:
    from core.config import HUBSPOT_API_KEY

BASE_URL = "https://api.hubapi.com"

headers = {
    "Authorization": f"Bearer {HUBSPOT_API_KEY}",
    "Content-Type": "application/json"
}

def create_contact(lead: dict) -> str:
    """
    Creates a contact in HubSpot and returns the contact ID.
    """
    url = f"{BASE_URL}/crm/v3/objects/contacts"

    props = {
        "hs_lead_status": "NEW"
    }

    name = lead.get("name", "").strip()
    if name:
        parts = name.split()
        props["firstname"] = parts[0]
        if len(parts) > 1:
            props["lastname"] = " ".join(parts[1:])

    if lead.get("email"):
        props["email"] = lead.get("email")
    if lead.get("title"):
        props["jobtitle"] = lead.get("title")
    if lead.get("company"):
        props["company"] = lead.get("company")
    if lead.get("website"):
        props["website"] = lead.get("website")
    if lead.get("linkedin"):
        props["hs_linkedin_url"] = lead.get("linkedin")

    payload = {"properties": props}

    response = httpx.post(url, json=payload, headers=headers)

    if response.status_code == 201:
        contact_id = response.json()["id"]
        print(f"Created contact: {lead.get('name')} (ID: {contact_id})")
        return contact_id
    elif response.status_code == 409:
        # contact already exists — fetch their ID instead
        print(f"Contact already exists: {lead.get('name')} — fetching existing ID")
        return get_existing_contact_id(lead.get("email", ""))
    else:
        print(f"Failed to create contact: {response.status_code} {response.text}")
        return ""


def get_existing_contact_id(email: str) -> str:
    """
    Fetches existing contact ID by email.
    """
    if not email:
        return ""
    url = f"{BASE_URL}/crm/v3/objects/contacts/search"
    payload = {
        "filterGroups": [{
            "filters": [{
                "propertyName": "email",
                "operator": "EQ",
                "value": email
            }]
        }]
    }
    response = httpx.post(url, json=payload, headers=headers)
    if response.status_code == 200:
        results = response.json().get("results", [])
        if results:
            return results[0]["id"]
    return ""


def log_email_activity(contact_id: str, lead: dict) -> bool:
    """
    Logs the generated email as a note on the contact in HubSpot.
    """
    if not contact_id:
        print("No contact ID — skipping activity log")
        return False

    url = f"{BASE_URL}/crm/v3/objects/notes"

    pain_points = lead.get('pain_points', [])
    if isinstance(pain_points, list):
        pain_points_str = ', '.join(pain_points)
    else:
        pain_points_str = str(pain_points)

    note_body = f"""PIPELINEAI OUTREACH LOG
----------------------
Subject: {lead.get('email_subject', '')}
Preview: {lead.get('email_preview', '')}

Email Body:
{lead.get('email_body', '')}

----------------------
Company Summary: {lead.get('company_summary', '')}
Pain Points: {pain_points_str}
Personalization Hook: {lead.get('personalization_hook', '')}
"""

    payload = {
        "properties": {
            "hs_note_body": note_body,
            "hs_timestamp": _get_timestamp()
        }
    }

    response = httpx.post(url, json=payload, headers=headers)

    if response.status_code == 201:
        note_id = response.json()["id"]
        # associate note with contact
        assoc_url = f"{BASE_URL}/crm/v3/objects/notes/{note_id}/associations/contacts/{contact_id}/note_to_contact"
        httpx.put(assoc_url, headers=headers)
        print(f"Logged email activity for contact {contact_id}")
        return True
    else:
        print(f"Failed to log activity: {response.status_code} {response.text}")
        return False


def update_lead_status(contact_id: str, status: str) -> bool:
    """
    Updates lead status in HubSpot.
    Status options: NEW, OPEN, IN_PROGRESS, OPEN_DEAL, UNQUALIFIED, ATTEMPTED_TO_CONTACT, CONNECTED, BAD_TIMING
    """
    if not contact_id:
        return False
    url = f"{BASE_URL}/crm/v3/objects/contacts/{contact_id}"
    payload = {
        "properties": {
            "hs_lead_status": status
        }
    }
    response = httpx.patch(url, json=payload, headers=headers)
    return response.status_code == 200


def _get_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


if __name__ == "__main__":
    # test with the full lead from Day 3
    test_lead = {
        "name": "Jane Doe",
        "title": "Head of Revenue",
        "company": "Notion",
        "email": "jane.doe@notion.so",
        "website": "https://www.notion.so",
        "linkedin": "https://www.linkedin.com/in/janedoe",
        "company_summary": "Notion provides an AI-powered workspace that unifies knowledge and automates routine tasks.",
        "pain_points": [
            "Scattered information and knowledge silos.",
            "Manual repetitive tasks like triaging feedback.",
            "Delays in time-critical operations."
        ],
        "personalization_hook": "Michael Truell's comment about staying small while doing a lot.",
        "email_subject": "Michael Truell's take on staying small – a quick thought",
        "email_preview": "Saw Michael Truell's comment — thought you might find this relevant.",
        "email_body": "Hi Jane,\n\nI saw Michael Truell's comment about Notion staying small while handling big workloads..."
    }

    contact_id = create_contact(test_lead)
    if contact_id:
        log_email_activity(contact_id, test_lead)
