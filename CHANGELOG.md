# Changelog

## 3.0.0
- Deterministic grounding check on every draft (numbers and names must exist in the sources).
- Evaluation harness with 12 synthetic cases, prompt-version tagging, offline mode and a regression gate.
- Per-call LLM tracking (tokens, latency, persona), fallback model, Prometheus `/metrics`, usage in Analytics.
- Alembic migrations replace the hand-written ALTER TABLE code; drift test between models and migrations.
- Explicit PostgreSQL driver (psycopg2) and pinned dependencies; tests run on SQLite and PostgreSQL.
- CI (lint, tests on both databases, offline eval, dashboard build), Dockerfile and docker-compose.

### Found by benchmarking and fixed in 3.0.0
- A CSV row with a trailing comma crashed the whole run.
- When research came back empty the pipeline still wrote and approved an email; it now stops with an error.
- The paid model fact-check ran even after the rules had already rejected the draft; it is now skipped.
- The grounding check flagged possessives ("Lindqvist's") and missed spelled-out percentages and "dozens of".

## 2.x
- Approval workflow, dry-run sending with daily cap, follow-ups, redraft, API key auth.
