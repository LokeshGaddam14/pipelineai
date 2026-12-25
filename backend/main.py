import secrets
import threading
import uuid
from collections import Counter
from datetime import datetime, timedelta

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

try:
    from backend.core import config, database as db, metrics
    from backend.agents import crew
    from backend.core.pipeline import run_pipeline
    from backend.integrations import hunter, mailer, inbox
except ModuleNotFoundError:
    from core import config, database as db, metrics
    from agents import crew
    from core.pipeline import run_pipeline
    from integrations import hunter, mailer, inbox

app = FastAPI(title="PipelineAI", version="3.0.0")
db.init_db()

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# One send at a time, so two requests cannot both pass the checks. Works for a single server process.
SEND_LOCK = threading.Lock()


def require_key(x_api_key: str = Header(default="")):
    """Every data endpoint needs the X-API-Key header to match APP_API_KEY."""
    if not config.APP_API_KEY:
        raise HTTPException(503, "APP_API_KEY is not set on the server. Set it in the environment and restart.")
    if not secrets.compare_digest(x_api_key.encode(), config.APP_API_KEY.encode()):
        raise HTTPException(401, "Wrong or missing API key")


class RunRequest(BaseModel):
    industry: str = "Pre-seed founders"
    source: str = "apollo"            # apollo | hn_hiring | csv | funding_news
    keywords: list[str] = ["AI", "agents", "automation"]
    max_leads: int = 5
    csv_text: str = ""


class RedraftRequest(BaseModel):
    instruction: str = ""


class LeadUpdate(BaseModel):
    name: str | None = None
    title: str | None = None
    email: str | None = None
    email_subject: str | None = None
    email_body: str | None = None
    status: str | None = None
    notes: str | None = None
    followup_body: str | None = None


def run_job(job_id: str, icp: dict, max_leads: int):
    db.update_job(job_id, status="running")
    try:
        run_pipeline(icp=icp, max_leads=max_leads, on_progress=lambda **kw: db.update_job(job_id, **kw))
        db.update_job(job_id, status="completed")
    except Exception as e:
        db.update_job(job_id, status="failed", error=f"{type(e).__name__}: {e}")


# ---- open endpoints (no data) ----
@app.api_route("/", methods=["GET", "HEAD"])
def root():
    return {"message": "PipelineAI is running"}


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"status": "ok", "version": "3.0.0"}


# ---- protected endpoints ----
@app.get("/settings/status", dependencies=[Depends(require_key)])
def settings_status():
    return {
        "dry_run": config.SEND_DRY_RUN,
        "smtp_configured": mailer.smtp_configured(),
        "daily_cap": config.DAILY_SEND_CAP,
        "verify_before_send": config.VERIFY_BEFORE_SEND,
        "sent_last_24h": db.count_sent_last_24h(),
        "hunter_configured": bool(config.HUNTER_API_KEY),
        "apify_configured": bool(config.APIFY_API_KEY),
    }


@app.post("/pipeline/run", dependencies=[Depends(require_key)])
def start_pipeline(request: RunRequest, background_tasks: BackgroundTasks):
    if request.source not in ("apollo", "hn_hiring", "csv", "funding_news"):
        raise HTTPException(400, "source must be apollo, hn_hiring, csv or funding_news")
    if request.source == "csv" and not request.csv_text.strip():
        raise HTTPException(400, "Paste your CSV first (header: name,title,company,email,website,linkedin)")
    if db.any_job_active():
        raise HTTPException(409, "A run is already in progress. Wait for it to finish.")
    job_id = str(uuid.uuid4())[:8]
    db.create_job(job_id)
    icp = {
        "industry": request.industry, "source": request.source,
        "keywords": request.keywords, "csv_text": request.csv_text,
    }
    background_tasks.add_task(run_job, job_id, icp, max(1, min(request.max_leads, 25)))
    return {"job_id": job_id, "message": "Pipeline started"}


@app.get("/pipeline/status/{job_id}", dependencies=[Depends(require_key)])
def job_status(job_id: str):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/leads", dependencies=[Depends(require_key)])
def get_leads():
    return db.get_all_leads()


@app.put("/leads/{lead_id}", dependencies=[Depends(require_key)])
def edit_lead(lead_id: str, update: LeadUpdate):
    fields = update.model_dump(exclude_none=True)
    if "status" in fields and fields["status"] not in db.ALLOWED_STATUSES:
        raise HTTPException(400, f"status must be one of {sorted(db.ALLOWED_STATUSES)}")
    if fields.get("status") == "sent":
        raise HTTPException(400, "Use the send endpoint; 'sent' is only set after a real send")
    current = db.get_lead(lead_id)
    if current and current["sent_at"] and fields.get("status") not in (None, "replied"):
        raise HTTPException(400, "This lead was already emailed. Its status can only change to 'replied'.")
    lead = db.update_lead(lead_id, fields)
    if not lead:
        raise HTTPException(404, "Lead not found")
    return lead


@app.post("/leads/{lead_id}/send", dependencies=[Depends(require_key)])
def send_lead(lead_id: str):
    with SEND_LOCK:
        return _send_first(lead_id)


def _send_first(lead_id: str):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    if lead["status"] != "approved":
        raise HTTPException(400, "Approve the lead first. Only approved leads can be sent.")
    if not lead["email"] or not lead["email_body"] or not lead["email_subject"]:
        raise HTTPException(400, "Lead needs an email address, subject and body")
    if db.count_sent_last_24h() >= config.DAILY_SEND_CAP:
        raise HTTPException(429, f"Daily cap reached ({config.DAILY_SEND_CAP} per 24h). Try tomorrow.")
    if config.SEND_DRY_RUN:
        return {"sent": False, "dry_run": True,
                "message": "Dry run: nothing was sent. Set SEND_DRY_RUN=false on the server to send for real."}
    if not mailer.smtp_configured():
        raise HTTPException(400, "SMTP_USER and SMTP_APP_PASSWORD are not set on the server")
    if config.VERIFY_BEFORE_SEND and hunter.verify_email(lead["email"]) == "invalid":
        raise HTTPException(400, "Hunter says this address does not exist. Fix the email or skip this lead.")
    try:
        message_id = mailer.send_email(lead["email"], lead["email_subject"], lead["email_body"])
    except Exception as e:
        raise HTTPException(502, f"Send failed: {type(e).__name__}") from e
    db.mark_sent(lead_id, message_id or "")
    return {"sent": True, "dry_run": False}


@app.post("/leads/{lead_id}/redraft", dependencies=[Depends(require_key)])
def redraft_lead(lead_id: str, req: RedraftRequest):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    if lead["status"] in ("sent", "replied"):
        raise HTTPException(400, "Already sent. Use the follow-up instead.")
    try:
        out = crew.redraft(lead, config.load_sender_profile(), req.instruction)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    draft, audit = out["draft"], out["audit"]
    if not draft.get("body"):
        raise HTTPException(502, "The model returned no usable email. Try again.")
    passed = audit.get("pass")
    persona_notes = {**lead["persona_notes"], "audit": audit}
    fields = {"email_subject": draft.get("subject", ""), "email_body": draft["body"],
              "status": "drafted" if passed and lead["email"] else ("needs_email" if passed else "needs_review"),
              "notes": "" if passed else "Fact-check flagged: " + "; ".join((audit.get("problems") or []) + (audit.get("tone_flags") or []))}
    updated = db.update_lead(lead_id, fields)
    db.update_persona_notes(lead_id, persona_notes)
    return db.get_lead(lead_id) or updated


@app.post("/leads/{lead_id}/followup/draft", dependencies=[Depends(require_key)])
def draft_followup(lead_id: str):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    if lead["status"] != "sent":
        raise HTTPException(400, "Follow-ups are only for leads you already emailed and who have not replied.")
    out = crew.write_followup(lead, config.load_sender_profile())
    if not out["body"]:
        raise HTTPException(502, "The model returned no usable follow-up. Try again.")
    db.update_lead(lead_id, {"followup_body": out["body"], "notes": ("Follow-up flagged: " + "; ".join(out["problems"])) if out["problems"] else ""})
    return db.get_lead(lead_id)


@app.post("/leads/{lead_id}/followup/send", dependencies=[Depends(require_key)])
def send_followup(lead_id: str):
    with SEND_LOCK:
        return _send_followup(lead_id)


def _send_followup(lead_id: str):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    if lead["status"] != "sent":
        raise HTTPException(400, "Only leads you already emailed (and who have not replied) can get a follow-up.")
    if lead["followup_sent_at"]:
        raise HTTPException(400, "A follow-up was already sent. One follow-up is the limit; more reads as spam.")
    if not lead["followup_body"].strip():
        raise HTTPException(400, "Draft the follow-up first.")
    sent_at = datetime.fromisoformat(lead["sent_at"])
    if (db._utcnow() - sent_at) < timedelta(days=config.MIN_FOLLOWUP_DAYS):
        raise HTTPException(400, f"Wait at least {config.MIN_FOLLOWUP_DAYS} days after the first email.")
    if db.count_sent_last_24h() >= config.DAILY_SEND_CAP:
        raise HTTPException(429, f"Daily cap reached ({config.DAILY_SEND_CAP} per 24h). Try tomorrow.")
    if config.SEND_DRY_RUN:
        return {"sent": False, "dry_run": True, "message": "Dry run: nothing was sent."}
    if not mailer.smtp_configured():
        raise HTTPException(400, "SMTP_USER and SMTP_APP_PASSWORD are not set on the server")
    if not config.SEND_DRY_RUN:
        try:
            inbox.sync_replies()
        except Exception as e:
            raise HTTPException(502, "Could not check for replies, so the follow-up was not sent.") from e
        if db.get_lead(lead_id)["status"] == "replied":
            raise HTTPException(400, "They already replied. Answer them yourself.")
    try:
        mailer.send_email(lead["email"], "Re: " + lead["email_subject"], lead["followup_body"],
                          in_reply_to=lead["message_id"], include_opt_out=False)
    except Exception as e:
        raise HTTPException(502, f"Send failed: {type(e).__name__}") from e
    db.mark_followup_sent(lead_id)
    return {"sent": True, "dry_run": False}


@app.get("/metrics", dependencies=[Depends(require_key)])
def prometheus_metrics():
    """Prometheus text format. Protected like everything else except /health."""
    return Response(content=metrics.render(), media_type=metrics.CONTENT_TYPE)


@app.post("/replies/sync", dependencies=[Depends(require_key)])
def replies_sync():
    if not mailer.smtp_configured():
        raise HTTPException(400, "SMTP_USER and SMTP_APP_PASSWORD are not set on the server")
    try:
        return inbox.sync_replies()
    except Exception as e:
        raise HTTPException(502, f"Could not read the inbox: {type(e).__name__}") from e


@app.get("/analytics/summary", dependencies=[Depends(require_key)])
def analytics():
    leads = db.get_all_leads()
    by_status = Counter(l["status"] for l in leads)
    total = len(leads)
    return {
        "total_leads": total,
        "by_status": dict(by_status),
        "ready_to_review": by_status.get("drafted", 0) + by_status.get("needs_review", 0),
        "approved": by_status.get("approved", 0),
        "sent": by_status.get("sent", 0),
        "replied": by_status.get("replied", 0),
        "reply_rate": round(by_status.get("replied", 0) / mailed * 100, 1) if (mailed := by_status.get("sent", 0) + by_status.get("replied", 0)) else 0,
        "by_source": _by_source(leads),
        "companies_targeted": sorted({l["company"] for l in leads if l["company"]}),
        "llm_usage": _llm_usage(leads),
    }


def _by_source(leads: list[dict]) -> dict:
    out = {}
    for l in leads:
        if l["status"] in ("sent", "replied"):
            row = out.setdefault(l.get("source") or "unknown", {"emailed": 0, "replied": 0})
            row["emailed"] += 1
            row["replied"] += l["status"] == "replied"
    return out


def _llm_usage(leads: list[dict]) -> dict:
    """Token and latency totals from the per-lead run metrics stored with each draft."""
    per_lead = [l["persona_notes"]["metrics"] for l in leads if (l.get("persona_notes") or {}).get("metrics")]
    n = len(per_lead)
    return {
        "leads_measured": n,
        "input_tokens": sum(m.get("input_tokens", 0) for m in per_lead),
        "output_tokens": sum(m.get("output_tokens", 0) for m in per_lead),
        "avg_calls_per_lead": round(sum(m.get("calls", 0) for m in per_lead) / n, 1) if n else 0,
        "avg_latency_ms_per_lead": round(sum(m.get("latency_ms", 0) for m in per_lead) / n) if n else 0,
        "leads_that_used_fallback_model": sum(1 for m in per_lead if m.get("fallback_used")),
    }
