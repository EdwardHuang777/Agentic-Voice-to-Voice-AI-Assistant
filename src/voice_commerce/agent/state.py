"""LangGraph state definition. Owner: C (Leo37257).

Everything in the state is a plain dict / list / str / number (pydantic models are stored as
`model_dump(mode="json")`), so the InMemorySaver checkpointer can always serialize it.

Per-turn fields are reset by `runner.run_agent` on every call. Fields that must survive between turns of
one session (`history`, `last_hits`, `last_recommendations`) are simply not passed in, so the checkpointer
(thread_id = session_id) keeps them. Lists that nodes extend (trace, safety, tool_calls, prompts_used)
are written by read-modify-write, which is safe because nodes run one after another.
"""
from __future__ import annotations

import operator
from typing import Annotated, TypedDict


class AgentState(TypedDict, total=False):
    # identity / input
    session_id: str
    run_id: str
    started_at: float              # time.perf_counter() at graph entry
    transcript: str                # original user text
    query: str                     # PII-masked text that every later node and tool sees
    # memory (persists across turns of a session)
    history: Annotated[list[dict[str, str]], operator.add]   # [{"user": ..., "assistant": ...}]
    last_hits: list[dict]          # ProductHit dumps shown last turn
    last_recommendations: list[dict]
    # per turn
    intent: dict | None
    plan: dict | None
    rag_results: list[dict]        # ProductHit dumps that passed the hard constraints
    web_results: list[dict]        # WebResult dumps plus a "cite_id" ("W1", ...)
    reconciliations: list[dict]
    display: dict[str, dict]       # doc_id -> {price, price_source, live_price, live_url, availability, conflict_note}
    draft: dict | None             # {"answer_text", "spoken_summary", "picks": [{"doc_id","why"}]}
    recommendations: list[dict]
    citations: list[dict]
    answer_text: str
    answer_lead: str
    follow_up: str
    warnings: list[str]            # child-safety / caution sentences added by the output guard
    spoken_summary: str
    critic: dict | None
    safety: list[dict]
    trace: list[dict]
    tool_calls: list[dict]
    prompts_used: list[str]
    retry_pending: bool            # retriever asks the planner for a relaxed plan
    retry_count: int               # query-relaxation retries used (max 1)
    revise_count: int              # critic revisions used (max 1)
    guard_loop: bool               # output guard sent the draft back to the answerer
    force_template: bool
    guard_revise_count: int        # output-guard revisions used (max 1)
    relaxed: list[str]             # soft constraints dropped on the retry
    feedback: str                  # critic / output-guard feedback for the answerer's revision
    final_kind: str                # "answer" | "blocked" | "clarify" | "out_of_scope" | "chitchat" | "no_results"
    caution_notes: list[str]
    relevance: str                 # "ok" | "weak" | "not_carried" (best retrieval score vs A's calibration)
    result: dict | None
