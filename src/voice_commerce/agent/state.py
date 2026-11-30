"""LangGraph state. Owner: C (Leo37257).

Plain JSON-able values only (pydantic models are stored as `model_dump(mode="json")`) so the InMemorySaver
checkpointer can serialize them. `history` and `shown_products` persist between turns of a session (the
checkpointer keeps them because `runner._turn_input` does not pass them); both are fixed-length queues.
Every other field is per turn and reset by the runner. Text fields hold the masked user message only.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, TypedDict

HISTORY_TURNS = 5
SHOWN_PRODUCTS = 10


def keep_last(n: int) -> Callable[[list, list], list]:
    """LangGraph reducer: append the update, keep the newest `n` items."""
    def reduce(current: list | None, update: list | None) -> list:
        return [*(current or []), *(update or [])][-n:]
    return reduce


def merge_maps(current: dict | None, update: dict | None) -> dict:
    """LangGraph reducer: add the update's entries (the session's placeholder -> name map only grows)."""
    return {**(current or {}), **(update or {})}


class AgentState(TypedDict, total=False):
    # identity / input
    session_id: str
    run_id: str
    started_at: float
    transcript: str                     # what the user said (never sent past the input guard)
    masked: str                         # PII-masked message: the only text later nodes see
    # memory (persists across turns)
    history: Annotated[list[dict], keep_last(HISTORY_TURNS)]          # {"user": masked, "assistant": spoken}
    shown_products: Annotated[list[dict], keep_last(SHOWN_PRODUCTS)]  # ProductHit dumps shown to the user
    pii_map: Annotated[dict, merge_maps]   # "[PERSON:FIRST_NAME#1]" -> "Tom", numbered per session; local memory only:
                                           # never sent to an external service, restored only in the reply to the shopper
    # per turn
    guard: dict | None
    router: dict | None                 # RouterOutput dump (with n / p ids)
    strategy: dict | None               # Strategy dump
    budget: dict | None                 # {"rag": int, "web": int}
    tasks: list[dict]
    evidence: dict | None               # Evidence dump
    answer: dict | None                 # AnswerOutput dump
    recommendations: list[dict]
    critic: dict | None                 # {"report": CriticReport dump}: the answerer's code checks, for E's evaluation
    final_kind: str                     # answer | blocked | guard_unavailable | chitchat | out_of_scope | clarify | apology
    reply_source: str                   # template | router (router-written replies are checked by ProofAgent)
    lead_source: str                    # llm | code: only LLM-written answer text is checked by ProofAgent
    answer_text: str
    trace: list[dict]
    tool_calls: list[dict]
    safety: list[dict]
    prompts_used: list[str]
    result: dict | None
