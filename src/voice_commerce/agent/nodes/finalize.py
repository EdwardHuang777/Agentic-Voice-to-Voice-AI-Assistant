"""finalize node: builds the AgentResult for every path (answer / blocked / clarify / out-of-scope / chitchat /
no results), updates session memory, and writes logs/runs/<run_id>.json. Owner: C (Leo37257)."""
from __future__ import annotations

import time

from voice_commerce.agent.nodes._common import trace, truncate_words
from voice_commerce.agent.nodes.answerer import select_evidence
from voice_commerce.llm.provider import model_name
from voice_commerce.logging_utils import write_run
from voice_commerce.schemas import AgentResult


def finalize_node(state: dict) -> dict:
    t0 = time.perf_counter()
    answer = state.get("answer_text") or "Sorry, something went wrong. Please try again."
    spoken = state.get("spoken_summary") or truncate_words(answer.split("\n")[0])
    recs = state.get("recommendations", []) if state.get("final_kind") == "answer" else []
    cites = state.get("citations", []) if recs else []
    ev = [*state.get("trace", [])]
    update: dict = {}
    if recs:  # memory for follow-ups like "which one is cheapest?"
        shown = {r["doc_id"] for r in recs}
        update["last_hits"] = [h for h in select_evidence(state) if h["doc_id"] in shown]
        update["last_recommendations"] = recs
    update["history"] = [{"user": state["query"], "assistant": spoken}]
    state = {**state, **update, "trace": ev}
    tr = trace(state, "finalize", t0, f"{state.get('final_kind', 'answer')}; {len(recs)} recommendation(s)")
    result = AgentResult(
        run_id=state["run_id"], session_id=state["session_id"], transcript=state["transcript"], answer_text=answer,
        spoken_summary=spoken, recommendations=recs, citations=cites, intent=state.get("intent"), plan=state.get("plan"),
        tool_calls=state.get("tool_calls", []), reconciliations=state.get("reconciliations", []),
        safety=state.get("safety", []), critic=state.get("critic"), trace=tr, prompts_used=state.get("prompts_used", []),
        model=model_name("default"), total_latency_ms=round((time.perf_counter() - state["started_at"]) * 1000, 1),
    )
    try:
        write_run(result)
    except OSError:
        pass
    update["result"] = result.model_dump(mode="json")
    update["trace"] = tr
    return update
