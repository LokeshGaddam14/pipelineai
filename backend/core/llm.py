"""
Every model call in the app goes through ask_json(). That gives one place for:
  - robust JSON parsing,
  - retries with backoff,
  - a fallback model if the primary keeps failing,
  - per-call tracking (latency, tokens, outcome) for run metrics and Prometheus.
"""
import contextvars
import json
import re
import time

try:
    from backend.core import metrics
    from backend.core.config import GROQ_API_KEY, GROQ_FALLBACK_MODEL, GROQ_MODEL
except ModuleNotFoundError:
    from core import metrics
    from core.config import GROQ_API_KEY, GROQ_FALLBACK_MODEL, GROQ_MODEL

_models: dict = {}
_run_calls: contextvars.ContextVar = contextvars.ContextVar("llm_run_calls", default=None)


def _get_llm(model: str):
    if model not in _models:
        from langchain_groq import ChatGroq
        _models[model] = ChatGroq(api_key=GROQ_API_KEY, model=model, temperature=0.4)
    return _models[model]


# ---------- per-run tracking ----------
def begin_run() -> list:
    """Start collecting call records for one unit of work (one lead). Returns the live list."""
    calls: list = []
    _run_calls.set(calls)
    return calls


def summarize(calls: list) -> dict:
    return {
        "calls": len(calls),
        "failed_calls": sum(1 for c in calls if not c["ok"]),
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "latency_ms": round(sum(c["latency_ms"] for c in calls)),
        "models": sorted({c["model"] for c in calls}),
        "fallback_used": any(c["fallback"] for c in calls),
        "by_persona": {
            p: {"calls": sum(1 for c in calls if c["label"] == p),
                "latency_ms": round(sum(c["latency_ms"] for c in calls if c["label"] == p))}
            for p in sorted({c["label"] for c in calls})
        },
    }


def _record(label, model, ok, latency_s, usage, fallback, error=""):
    usage = usage or {}
    record = {
        "label": label, "model": model, "ok": ok, "latency_ms": latency_s * 1000, "fallback": fallback,
        "input_tokens": int(usage.get("input_tokens") or 0), "output_tokens": int(usage.get("output_tokens") or 0),
        "error": error,
    }
    metrics.LLM_CALLS.labels(label, "ok" if ok else (error or "error")).inc()
    metrics.LLM_LATENCY.labels(label).observe(latency_s)
    metrics.LLM_TOKENS.labels("input").inc(record["input_tokens"])
    metrics.LLM_TOKENS.labels("output").inc(record["output_tokens"])
    calls = _run_calls.get()
    if calls is not None:
        calls.append(record)


# ---------- parsing ----------
def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply, even if wrapped in ```json fences or chatter."""
    if not text:
        return {}
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


# ---------- the one entry point ----------
def ask_json(system: str, user: str, retries: int = 2, label: str = "llm") -> dict:
    """System + user message in, parsed JSON dict out. Returns {} if no model ever gives valid JSON."""
    models = [GROQ_MODEL]
    if GROQ_FALLBACK_MODEL and GROQ_FALLBACK_MODEL != GROQ_MODEL:
        models.append(GROQ_FALLBACK_MODEL)

    for index, model in enumerate(models):
        for attempt in range(retries + 1):
            started = time.perf_counter()
            try:
                reply = _get_llm(model).invoke([("system", system), ("human", user)])
                data = extract_json(reply.content if hasattr(reply, "content") else str(reply))
                usage = getattr(reply, "usage_metadata", None)
                _record(label, model, bool(data), time.perf_counter() - started, usage, index > 0,
                        "" if data else "invalid_json")
                if data:
                    return data
            except Exception as e:  # rate limit, network, bad key...
                _record(label, model, False, time.perf_counter() - started, None, index > 0, type(e).__name__)
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    print("LLM failed on every model and retry")
    return {}
