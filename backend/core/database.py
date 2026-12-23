import json
import uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


from alembic import command
from alembic.config import Config
from sqlalchemy import Column, DateTime, Integer, String, Text, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

try:
    from backend.core.config import DATABASE_URL
except ModuleNotFoundError:
    from core.config import DATABASE_URL

_is_sqlite = "sqlite" in (DATABASE_URL or "")
_connect_args = (
    {"check_same_thread": False}
    if _is_sqlite
    else ({"sslmode": "require"} if DATABASE_URL and "sslmode=" not in DATABASE_URL else {})
)

engine = create_engine(
    DATABASE_URL,
    connect_args=_connect_args,
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

# Lifecycle of a lead:
#   needs_contact -> (you add name/email) -> drafted -> approved -> sent -> replied
#   needs_email, needs_review, skipped, error are side states
ALLOWED_STATUSES = {
    "drafted", "needs_review", "needs_email", "needs_contact",
    "approved", "sent", "replied", "skipped", "error",
}
EDITABLE_FIELDS = {"name", "title", "email", "email_subject", "email_body", "status", "notes", "followup_body"}


class Lead(Base):
    __tablename__ = "leads"
    id = Column(String, primary_key=True)
    name = Column(String)
    title = Column(String)
    company = Column(String)
    email = Column(String)
    website = Column(String)
    linkedin = Column(String)
    company_summary = Column(Text)
    pain_points = Column(Text)  # JSON list stored as text
    personalization_hook = Column(Text)
    email_subject = Column(String)
    email_body = Column(Text)
    email_preview = Column(String)
    contact_id = Column(String)
    status = Column(String)
    created_at = Column(DateTime, default=_utcnow)
    # added in v2
    domain = Column(String)
    source = Column(String)
    persona_notes = Column(Text)  # JSON: research facts, founder analysis, audit result
    notes = Column(Text)
    sent_at = Column(DateTime)
    updated_at = Column(DateTime)
    followup_body = Column(Text)
    followup_sent_at = Column(DateTime)
    message_id = Column(String)


class Job(Base):
    __tablename__ = "jobs"
    id = Column(String, primary_key=True)
    status = Column(String)
    total = Column(Integer, default=0)
    successful = Column(Integer, default=0)
    failed = Column(Integer, default=0)
    error = Column(Text)
    created_at = Column(DateTime, default=_utcnow)


MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def run_migrations() -> None:
    """Bring the database to the latest schema. Safe to call on every startup and on any starting state.
    Single instance assumed: do not start several app copies at once against an un-migrated database."""
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")


def init_db():
    run_migrations()
    # A job still 'running' after a restart will never finish. Mark it so the UI stops waiting.
    db = SessionLocal()
    try:
        for j in db.query(Job).filter(Job.status.in_(["running", "queued"])).all():
            j.status = "failed"
            j.error = "Server restarted while this job was running"
        db.commit()
    finally:
        db.close()


def _to_dict(l: Lead) -> dict:
    def _json(v, default):
        try:
            return json.loads(v) if v else default
        except Exception:
            return default

    return {
        "id": l.id,
        "name": l.name or "",
        "title": l.title or "",
        "company": l.company or "",
        "email": l.email or "",
        "website": l.website or "",
        "linkedin": l.linkedin or "",
        "company_summary": l.company_summary or "",
        "pain_points": _json(l.pain_points, []),
        "personalization_hook": l.personalization_hook or "",
        "email_subject": l.email_subject or "",
        "email_body": l.email_body or "",
        "email_preview": l.email_preview or "",
        "contact_id": l.contact_id or "",
        "status": l.status or "",
        "domain": l.domain or "",
        "source": l.source or "",
        "persona_notes": _json(l.persona_notes, {}),
        "notes": l.notes or "",
        "sent_at": str(l.sent_at) if l.sent_at else "",
        "followup_body": l.followup_body or "",
        "followup_sent_at": str(l.followup_sent_at) if l.followup_sent_at else "",
        "message_id": l.message_id or "",
        "created_at": str(l.created_at),
    }


def save_lead(lead: dict) -> str | None:
    """Insert a lead. Returns its id, or None if saving failed (the error is printed, never silent)."""
    db = SessionLocal()
    try:
        lead_id = str(uuid.uuid4())
        pain = lead.get("pain_points", [])
        record = Lead(
            id=lead_id,
            name=lead.get("name", ""),
            title=lead.get("title", ""),
            company=lead.get("company", ""),
            email=lead.get("email", ""),
            website=lead.get("website", ""),
            linkedin=lead.get("linkedin", ""),
            company_summary=lead.get("company_summary", ""),
            pain_points=json.dumps(pain if isinstance(pain, list) else [str(pain)]),
            personalization_hook=lead.get("personalization_hook", ""),
            email_subject=lead.get("email_subject", ""),
            email_body=lead.get("email_body", ""),
            email_preview=lead.get("email_preview", ""),
            contact_id=lead.get("contact_id", ""),
            status=lead.get("status", ""),
            domain=lead.get("domain", ""),
            source=lead.get("source", ""),
            persona_notes=json.dumps(lead.get("persona_notes", {})),
            notes=lead.get("notes", ""),
            updated_at=_utcnow(),
        )
        db.add(record)
        db.commit()
        return lead_id
    except Exception as e:
        print(f"DB save error: {e}")
        db.rollback()
        return None
    finally:
        db.close()


def get_all_leads() -> list[dict]:
    db = SessionLocal()
    try:
        return [_to_dict(l) for l in db.query(Lead).order_by(Lead.created_at.desc()).all()]
    finally:
        db.close()


def get_lead(lead_id: str) -> dict | None:
    db = SessionLocal()
    try:
        l = db.get(Lead, lead_id)
        return _to_dict(l) if l else None
    finally:
        db.close()


def update_lead(lead_id: str, fields: dict) -> dict | None:
    """Update only whitelisted fields. Returns the updated lead, or None if it does not exist."""
    db = SessionLocal()
    try:
        l = db.get(Lead, lead_id)
        if not l:
            return None
        for k, v in fields.items():
            if k in EDITABLE_FIELDS and v is not None:
                setattr(l, k, v)
        l.updated_at = _utcnow()
        db.commit()
        return _to_dict(l)
    finally:
        db.close()


def mark_sent(lead_id: str, message_id: str = "") -> None:
    db = SessionLocal()
    try:
        l = db.get(Lead, lead_id)
        if l:
            l.status = "sent"
            l.message_id = message_id or ""
            l.sent_at = _utcnow()
            l.updated_at = _utcnow()
            db.commit()
    finally:
        db.close()


def mark_followup_sent(lead_id: str) -> None:
    db = SessionLocal()
    try:
        l = db.get(Lead, lead_id)
        if l:
            l.followup_sent_at = _utcnow()
            l.updated_at = _utcnow()
            db.commit()
    finally:
        db.close()


def count_sent_last_24h() -> int:
    db = SessionLocal()
    try:
        since = _utcnow() - timedelta(hours=24)
        first = db.query(Lead).filter(Lead.sent_at != None, Lead.sent_at >= since).count()  # noqa: E711
        second = db.query(Lead).filter(Lead.followup_sent_at != None, Lead.followup_sent_at >= since).count()  # noqa: E711
        return first + second
    finally:
        db.close()


# ---- jobs (stored in the database so a server restart does not lose them) ----
def create_job(job_id: str) -> None:
    db = SessionLocal()
    try:
        db.add(Job(id=job_id, status="queued", total=0, successful=0, failed=0, error=""))
        db.commit()
    finally:
        db.close()


def update_job(job_id: str, **fields) -> None:
    db = SessionLocal()
    try:
        j = db.get(Job, job_id)
        if j:
            for k, v in fields.items():
                setattr(j, k, v)
            db.commit()
    finally:
        db.close()


def get_job(job_id: str) -> dict | None:
    db = SessionLocal()
    try:
        j = db.get(Job, job_id)
        if not j:
            return None
        return {
            "job_id": j.id, "status": j.status, "total": j.total or 0,
            "successful": j.successful or 0, "failed": j.failed or 0,
            "error": j.error or "",
        }
    finally:
        db.close()


def any_job_active() -> bool:
    db = SessionLocal()
    try:
        return db.query(Job).filter(Job.status.in_(["queued", "running"])).count() > 0
    finally:
        db.close()


def update_persona_notes(lead_id: str, notes: dict) -> None:
    db = SessionLocal()
    try:
        l = db.get(Lead, lead_id)
        if l:
            l.persona_notes = json.dumps(notes)
            db.commit()
    finally:
        db.close()
