# PipelineAI: founder outreach crew

Finds early-stage startups, reads their websites, works out what the founder cares about, and drafts a short email with a proposal, plus your demo links, for Gen AI role outreach. The model picks which pages to read (up to 3, only links found on the homepage). **You review, edit and approve every email. Nothing is sent automatically.**

It is built to stay safe when the model is wrong: every claim in a draft is checked against the source material by rules that do not depend on a model, and the quality of the writer is measured by an evaluation harness.


## Why you can trust a draft (and why you still read it)

- **Deterministic grounding check.** Numbers and capitalized names in the email are checked against the research facts, the founder read, your sender profile and the lead record. It is a rules check and can miss claims (see known limits). "Cut costs 60%" or "we did this for Stripe" fails the draft even if a model approves it. See `backend/agents/grounding.py`.
- **Rule checks:** length limit, banned phrases, one clear ask, no job-application tone.
- **Model fact-check** as a second opinion. It fails closed: if the model returns nothing, a human must look.
- **Human approval gate.** Only leads you approved can be sent. Sending is a dry run until you turn it off, capped per rolling 24 hours, optionally verified with Hunter first, and every first email carries an opt-out line.
- **Auth.** Every endpoint except `/health` needs the `X-API-Key` header.

Limit of the grounding check: it compares against the extracted research, not the raw website, so if the research step misreads a page the checker cannot know.

## Evaluation

```bash
python -m backend.evals.run_evals                  # live: uses your real model and sender profile (needs GROQ_API_KEY)
python -m backend.evals.run_evals --offline        # stub writer, no API calls: proves the harness works, measures nothing about the model
python -m backend.evals.run_evals --baseline backend/evals/results/<old>.json    # exit code 1 if quality dropped
```

12 synthetic companies (8 with rich facts, 3 with thin facts, 1 with real numbers in the facts) run through the writer and fact-checker. Each draft is scored on:

| Metric | Meaning |
| :-- | :-- |
| `grounded_rate` | share of drafts where every number and name is backed by a source |
| `within_length_rate` | body at most 120 words |
| `banned_free_rate` | none of the forbidden phrases |
| `no_job_ask_rate` | does not read like a job application |
| `one_question_rate` | exactly one question |
| `thin_restraint_rate` | on thin-fact cases, at most 70 words (it did not pad with invented detail) |
| `audit_passed_rate` | the model fact-checker's own verdict |
| `deterministic_pass_rate` | passes every rule gate above, independent of any model |

Reports are written to `backend/evals/results/` tagged with the **prompt version** (a fingerprint of all prompts) and model, so you can tell whether a change in quality came from the prompts or the model. Tests prove the harness catches a writer that invents statistics and names even when the model fact-checker approves it.

What it does not measure: real reply rates, or whether the research facts themselves were extracted correctly. The cases are synthetic and measure regressions in writing behavior.

Results from a live run go here after you run it: _not yet run with a real model_.

## Observability and reliability

- Every model call goes through one function that records latency, input and output tokens, and outcome per persona. Each draft stores its run metrics and the prompt version; the Analytics tab shows token totals and average time per lead.
- `GET /metrics` serves Prometheus metrics (`pipelineai_llm_calls_total`, `pipelineai_llm_latency_seconds`, `pipelineai_llm_tokens_total`, `pipelineai_leads_total`). It needs the API key like every other endpoint.
- Retries with backoff, then an optional fallback model (`GROQ_FALLBACK_MODEL`) if the primary keeps failing.
- Database schema is managed with Alembic migrations that run at startup and are safe on a fresh database, an old one, or a half-upgraded one. A test fails if the models and migrations ever drift apart.
- Jobs are stored in the database. A run interrupted by a restart is marked failed instead of hanging.
- Dependencies are pinned to the versions the tests ran against.

## Run it

```bash
cp .env.example .env            # add GROQ_API_KEY and APP_API_KEY at minimum
# edit backend/sender_profile.json: the writer may only claim what is in this file
pip install -r backend/requirements.txt
uvicorn backend.main:app --reload

cd frontend/dashboard && npm install && npm run dev      # dashboard asks for your APP_API_KEY
```

With Docker: `docker compose up --build` starts the API and a PostgreSQL database.

Where companies come from: your own CSV (most reliable), Hacker News "Who is hiring" (free), or Apollo through Apify (third-party scraper that can break and may breach Apollo's terms). Hunter's free tier is small (about 25 lookups a month).

## Tests

```bash
pip install -r backend/requirements-dev.txt
python -m pytest backend/tests -q
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/testdb python -m pytest backend/tests -q   # same suite on Postgres
```

84 tests. The model, the website scraper and Hunter are faked, so they run offline with no keys. The suite covers the grounding checker, the whole crew through the real LLM wrapper, migrations from old schemas, auth on every endpoint, the send rules (approval, daily cap, dry run, failed sends not recorded), follow-ups, metrics, and the eval harness itself. CI runs it on SQLite and on a PostgreSQL service, runs the offline eval, and builds the dashboard. The tests only ever touch `TEST_DATABASE_URL`, never `DATABASE_URL`.

## Benchmarks you can re-run

```bash
python -m bench.grounding_bench      # labeled emails: does the grounding check pass clean ones and catch invented ones?
DATABASE_URL=postgres://... python -m bench.pipeline_sim   # 20 simulated leads (bad sites, no founder, lying writer, dead fact-checker...) through the real pipeline
DATABASE_URL=postgres://... python -m bench.scale_bench    # API latency with 100 / 1,000 / 5,000 stored leads
```

The model, websites and Hunter are scripted in these, so they measure the system around the model, not the model. The labeled emails are hand-written by the author and include a set of known blind spots (claims with no number and no capitalized name, lowercase company names).

## Lead statuses

`needs_contact`, `needs_email`, `needs_review` (fact-check flagged), `drafted`, `approved`, `sent`, `replied`, `skipped`, `error`.

## Known gaps

- `GET /leads` returns every lead with its research notes, with no pagination: about 13 MB and about 1 s at 5,000 leads. Fine for a personal outreach list, not for a large one.
- The grounding check cannot see qualitative claims ("your competitor charges less") or lowercase invented names; the model fact-checker is the only guard for those.
- Single instance assumed: do not start several copies at once against an un-migrated database. Jobs run in-process, not on a queue.
- The eval cases are synthetic and the live eval needs your own API key; no live numbers are published here yet.
- Sending uses a personal Gmail with app password. Keep volume low (about 15 a day at most) or deliverability suffers.
- One shared API key, not per-user accounts.
- Email, Hunter, Apify and HubSpot integrations are tested against fakes, not live accounts.
