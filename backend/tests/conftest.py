import os
import tempfile

_tmp = tempfile.mkdtemp()
# Tests DROP and recreate tables. They only ever use TEST_DATABASE_URL (never DATABASE_URL, which may be a real database).
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_tmp}/test.db"
os.environ["APP_API_KEY"] = "test-key"
os.environ["SEND_DRY_RUN"] = "true"
os.environ["DAILY_SEND_CAP"] = "2"


def reset_db():
    """Empty database, then migrate it up from scratch (the same path a fresh deployment takes)."""
    from sqlalchemy import text

    from backend.core import database as db

    db.Base.metadata.drop_all(bind=db.engine)
    with db.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    db.init_db()
