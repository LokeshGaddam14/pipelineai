"""API latency with many stored leads (in-process, includes JSON serialization). Run once per database."""
import json
import statistics
import sys
import time
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

import backend.main as main
from backend.core import config, database as db

NOTES = {"facts": {"what_they_do": "x" * 120, "specific_details": [{"fact": "y" * 80, "evidence": "z" * 60}] * 3},
         "read": {"founder_read": "r" * 160, "likely_pains": ["p" * 60] * 3, "agentic_opportunity": "o" * 90},
         "audit": {"pass": True, "problems": [], "tone_flags": []}, "redrafts": 0, "prompt_version": "abcd1234",
         "metrics": {"calls": 4, "input_tokens": 400, "output_tokens": 160, "latency_ms": 3000, "fallback_used": False}}


def reset():
    db.Base.metadata.drop_all(bind=db.engine)
    with db.engine.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS alembic_version"))
    db.init_db()


def seed(n):
    s = db.SessionLocal()
    s.add_all([db.Lead(id=str(uuid.uuid4()), name=f"Founder {i}", title="Founder", company=f"Company {i}", email=f"f{i}@c{i}.com",
                       website=f"c{i}.com", company_summary="s" * 120, pain_points=json.dumps(["a" * 50] * 3),
                       personalization_hook="h" * 80, email_subject="invoice idea", email_body="b" * 450, status=["drafted", "approved", "sent", "needs_review"][i % 4],
                       persona_notes=json.dumps(NOTES), domain=f"c{i}.com", source="csv") for i in range(n)])
    s.commit(); s.close()


def timed(client, path, runs=5):
    ms, size = [], 0
    for _ in range(runs):
        t = time.perf_counter(); r = client.get(path, headers={"X-API-Key": config.APP_API_KEY}); ms.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, (path, r.status_code)
        size = len(r.content)
    return statistics.median(ms), size


if __name__ == "__main__":
    config.APP_API_KEY = "k"
    main.config.APP_API_KEY = "k"
    client = TestClient(main.app)
    out = []
    for n in (100, 1000, 5000):
        reset(); t = time.perf_counter(); seed(n); seeded = time.perf_counter() - t
        leads_ms, leads_kb = timed(client, "/leads")
        an_ms, _ = timed(client, "/analytics/summary")
        out.append({"dialect": db.engine.dialect.name, "n": n, "leads_ms": round(leads_ms), "leads_kb": round(leads_kb / 1024), "analytics_ms": round(an_ms)})
    print(json.dumps(out))
