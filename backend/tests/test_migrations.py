import sqlite3

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from backend.core import database as db


@pytest.fixture
def scratch_db(tmp_path, monkeypatch):
    """Point the app at a brand new SQLite file."""
    def make(prefill=None):
        path = tmp_path / "scratch.db"
        if prefill:
            conn = sqlite3.connect(path)
            conn.executescript(prefill)
            conn.commit()
            conn.close()
        engine = create_engine(f"sqlite:///{path}")
        monkeypatch.setattr(db, "engine", engine)
        monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine))
        return engine
    return make


def head_revision():
    cfg = Config()
    cfg.set_main_option("script_location", str(db.MIGRATIONS_DIR))
    return ScriptDirectory.from_config(cfg).get_current_head()


def model_columns(table):
    return {c.name for c in table.columns}


def test_fresh_database_matches_the_models_exactly(scratch_db):
    """If someone edits a model and forgets the migration, this fails."""
    engine = scratch_db()
    db.init_db()
    insp = inspect(engine)
    assert {c["name"] for c in insp.get_columns("leads")} == model_columns(db.Lead.__table__)
    assert {c["name"] for c in insp.get_columns("jobs")} == model_columns(db.Job.__table__)
    with engine.connect() as c:
        assert c.execute(text("select version_num from alembic_version")).scalar() == head_revision()


def test_running_twice_is_harmless(scratch_db):
    scratch_db()
    db.init_db()
    db.init_db()
    assert db.get_all_leads() == []


V1 = """CREATE TABLE leads (id VARCHAR PRIMARY KEY, name VARCHAR, title VARCHAR, company VARCHAR, email VARCHAR,
website VARCHAR, linkedin VARCHAR, company_summary TEXT, pain_points TEXT, personalization_hook TEXT,
email_subject VARCHAR, email_body TEXT, email_preview VARCHAR, contact_id VARCHAR, status VARCHAR, created_at DATETIME);
INSERT INTO leads (id, name, company, status, pain_points) VALUES ('old1', 'Old Lead', 'OldCo', 'success', '[]');"""


def test_original_v1_database_is_upgraded_and_keeps_its_data(scratch_db):
    scratch_db(V1)
    db.init_db()
    lead = db.get_lead("old1")
    assert lead["name"] == "Old Lead" and lead["notes"] == "" and lead["followup_body"] == ""
    assert db.get_job("nope") is None  # jobs table now exists


def test_database_that_an_older_version_half_patched_by_hand_still_converges(scratch_db):
    """Earlier releases added some columns with raw ALTER TABLE. Migrations must tolerate that."""
    scratch_db(V1 + "\nALTER TABLE leads ADD COLUMN domain TEXT;\nALTER TABLE leads ADD COLUMN source TEXT;"
               "\nALTER TABLE leads ADD COLUMN persona_notes TEXT;")
    db.init_db()
    assert db.get_lead("old1")["name"] == "Old Lead"
    assert {c["name"] for c in inspect(db.engine).get_columns("leads")} == model_columns(db.Lead.__table__)


def test_stale_running_jobs_are_failed_on_startup(scratch_db):
    scratch_db()
    db.init_db()
    db.create_job("j1")
    db.update_job("j1", status="running")
    db.init_db()
    assert db.get_job("j1")["status"] == "failed"
