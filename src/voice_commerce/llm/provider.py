"""Shared LLM and embedding factory (hosted APIs only). Maintained by C (Leo37257), usable by everyone.

It ships working so that nobody waits on anybody: A (wwang0731) uses `get_embeddings()` (and optionally
`get_chat_model("fast")` for attribute extraction), C (Leo37257) uses `get_chat_model()` in every node, and E (lucylyx03)
may use it for LLM-judge scoring.

    get_chat_model(role="default" | "fast") -> BaseChatModel   # settings.llm_model / llm_model_fast
    get_embeddings() -> Embeddings                            # settings.embedding_model

Both take LangChain "provider:model" strings, so changing provider is an `.env` edit:
    LLM_MODEL=anthropic:claude-opus-5-5 | openai:<model> | google_genai:<model>
    EMBEDDING_MODEL=openai:text-embedding-3-small | google_genai:<model> | cohere:<model>

Never import a provider SDK anywhere else. C (Leo37257) adds a `structured()` helper here for schema-constrained
output. Note: Claude Opus 5.5 / Sonnet 5.5 reject forced tool_choice, so use
`with_structured_output(..., method="json_schema")` for anthropic models.
"""
from __future__ import annotations

import time
from functools import cache
from typing import TypeVar

from pydantic import BaseModel

from voice_commerce.config import settings
from voice_commerce.logging_utils import append_jsonl, get_logger

log = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)


@cache
def get_chat_model(role: str = "default"):
    from langchain.chat_models import init_chat_model

    model = settings.llm_model_fast if role == "fast" and settings.llm_model_fast else settings.llm_model
    kwargs = {"max_tokens": settings.llm_max_tokens}
    if settings.llm_reasoning_effort and model.startswith("openai:"):
        kwargs["reasoning_effort"] = settings.llm_reasoning_effort
    if model.startswith("anthropic:") and settings.llm_thinking == "disabled":
        kwargs["thinking"] = {"type": "disabled"}  # thinking tokens eat max_tokens and truncated the answerer's JSON
    if settings.llm_base_url:
        kwargs["base_url"] = settings.llm_base_url
    return init_chat_model(model, **kwargs)


@cache
def get_embeddings():
    from langchain.embeddings import init_embeddings

    return init_embeddings(settings.embedding_model)


def model_name(role: str = "default") -> str:
    return settings.llm_model_fast if role == "fast" and settings.llm_model_fast else settings.llm_model


def log_llm_call(node: str, prompt_id: str, role: str, started: float, ok: bool, extra: dict | None = None) -> None:
    """One line per LLM call in logs/prompts.jsonl (prompt name + hash, model, latency)."""
    append_jsonl("prompts", {
        "node": node, "prompt_id": prompt_id, "model": model_name(role), "ok": ok,
        "latency_ms": round((time.perf_counter() - started) * 1000, 1), **(extra or {}),
    })


def structured(schema: type[T], system: str, user: str, role: str = "default", *, node: str = "", prompt_id: str = "") -> T:
    """Schema-constrained call. Anthropic models use json_schema (they reject forced tool_choice) and no
    temperature/top_p is sent. Validates the result and retries once; raises if both attempts fail."""
    from langchain_core.messages import HumanMessage, SystemMessage

    model = get_chat_model(role)
    method = "json_schema" if model_name(role).startswith("anthropic:") else None
    runnable = model.with_structured_output(schema, method=method) if method else model.with_structured_output(schema)
    messages = [SystemMessage(content=system), HumanMessage(content=user)]
    last: Exception | None = None
    for attempt in range(2):
        started = time.perf_counter()
        try:
            out = runnable.invoke(messages)
            if not isinstance(out, schema):
                out = schema.model_validate(out)
            log_llm_call(node, prompt_id, role, started, True, {"attempt": attempt + 1})
            return out
        except Exception as e:  # validation or API error: retry once
            last = e
            log_llm_call(node, prompt_id, role, started, False, {"attempt": attempt + 1, "error": str(e)[:200]})
            log.warning("structured(%s) attempt %d failed: %s", node, attempt + 1, e)
    raise RuntimeError(f"structured output failed for {node}: {last}")
