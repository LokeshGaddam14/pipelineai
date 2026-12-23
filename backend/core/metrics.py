"""Prometheus metrics. A private registry keeps tests and reloads from registering the same metric twice."""
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

registry = CollectorRegistry()

LLM_CALLS = Counter("pipelineai_llm_calls_total", "LLM calls by persona and outcome", ["persona", "outcome"], registry=registry)
LLM_LATENCY = Histogram(
    "pipelineai_llm_latency_seconds", "LLM call latency", ["persona"], registry=registry,
    buckets=(0.25, 0.5, 1, 2, 4, 8, 16, 32, 64),
)
LLM_TOKENS = Counter("pipelineai_llm_tokens_total", "Tokens used", ["direction"], registry=registry)
LEADS = Counter("pipelineai_leads_total", "Leads processed, by final status", ["status"], registry=registry)

CONTENT_TYPE = CONTENT_TYPE_LATEST


def render() -> bytes:
    return generate_latest(registry)
