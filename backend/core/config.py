import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# --- API keys (all optional except GROQ_API_KEY and APIFY_API_KEY for Apollo source) ---
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# Used once if the primary model keeps failing (rate limit, outage). Leave empty to disable.
GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "")
APIFY_API_KEY = os.getenv("APIFY_API_KEY")
HUNTER_API_KEY = os.getenv("HUNTER_API_KEY")
# HubSpot is optional now. Leave empty to skip CRM sync entirely.
HUBSPOT_API_KEY = os.getenv("HUBSPOT_API_KEY") or os.getenv("HUBSPOT_ACCESS_TOKEN")

# --- Database ---
_db_url = os.getenv("DATABASE_URL", "sqlite:///./pipelineai.db")
# Render/Heroku style URLs start with postgres://. Name the driver explicitly (psycopg2, the one in
# requirements.txt) because newer SQLAlchemy versions pick a different default for plain postgresql://.
for _prefix in ("postgres://", "postgresql://"):
    if _db_url.startswith(_prefix):
        _db_url = "postgresql+psycopg2://" + _db_url[len(_prefix):]
        break
DATABASE_URL = _db_url

# --- Security ---
# The dashboard sends this in the X-API-Key header. If it is not set, the API refuses requests.
APP_API_KEY = os.getenv("APP_API_KEY", "")
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "ALLOWED_ORIGINS",
        "https://pipelineai-dashboard.onrender.com,http://localhost:5173",
    ).split(",")
    if o.strip()
]

# --- Sending (Gmail SMTP). Dry run is ON by default: nothing is actually sent until you set it to false. ---
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_APP_PASSWORD = os.getenv("SMTP_APP_PASSWORD", "")
SEND_DRY_RUN = os.getenv("SEND_DRY_RUN", "true").lower() != "false"
DAILY_SEND_CAP = int(os.getenv("DAILY_SEND_CAP", "15"))
# Ask Hunter if an address exists before the first send. Bounces hurt your Gmail reputation. Costs Hunter credits.
VERIFY_BEFORE_SEND = os.getenv("VERIFY_BEFORE_SEND", "false").lower() == "true"
MIN_FOLLOWUP_DAYS = int(os.getenv("MIN_FOLLOWUP_DAYS", "3"))

# --- Who is sending (edit backend/sender_profile.json, not this file) ---
SENDER_PROFILE_PATH = Path(__file__).resolve().parent.parent / "sender_profile.json"


def add_demo_links(profile: dict) -> dict:
    """Append real Loom links to the signature in code, so the model can never invent or alter a URL."""
    demos = [f"{d['title']}: {d['url']}" for d in profile.get("demos", []) if str(d.get("url", "")).startswith("https://")]
    if demos:
        profile["signature"] = "\n".join([profile.get("signature", "").strip(), *demos]).strip()
    return profile


def load_sender_profile() -> dict:
    try:
        with open(SENDER_PROFILE_PATH, encoding="utf-8") as f:
            return add_demo_links(json.load(f))
    except Exception as e:
        print(f"Could not read sender_profile.json: {e}")
        return {}


# Used when a run does not specify its own settings
DEFAULT_ICP = {
    "industry": "Pre-seed founders",
    "source": "apollo",
    "employee_range": "1-10",
    "keywords": ["AI", "agents", "automation"],
}
