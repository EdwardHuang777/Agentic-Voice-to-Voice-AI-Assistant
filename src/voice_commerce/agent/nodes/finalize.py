"""finalize node: builds the AgentResult for every path (answer / blocked / clarify / out-of-scope / chitchat /
no results), updates session memory, and writes logs/runs/<run_id>.json. Owner: C (Leo37257)."""
from __future__ import annotations

import time

from voice_commerce.agent.nodes._common import trace, truncate_words
from voice_commerce.agent.nodes.answerer import select_evidence
from voice_commerce.llm.provider import model_name
from voice_commerce.logging_utils import write_run
from voice_commerce.schemas import AgentResult


def choose_display(state: dict, recs: list[dict]) -> str:
    """Layout for the UI, chosen in code."""
    if state.get("final_kind") == "blocked":
        return "safety"
    if not recs:
        return "text"  # clarify, chitchat, out of scope, no results, apology
    if len(recs) == 1:
        return "single_product"
    return "comparison" if ((state.get("intent") or {}).get("task") == "product_comparison") else "products"


def build_caveats(state: dict, recs: list[dict]) -> list[str]:
    """Short notes built from what the agent knows, never from LLM text."""
    out = [r["conflict_note"] for r in recs if r.get("conflict_note")]
    if recs and state.get("relaxed"):
        out.append(f"I loosened {', '.join(state['relaxed'])} but kept your budget and age.")
    if recs and any(t["tool"] == "web.search" and not t["ok"] for t in state.get("tool_calls", [])):
        out.append("Live prices couldn't be checked, so these are 2020 catalog prices.")
    web_ok = any(t["tool"] == "web.search" and t["ok"] for t in state.get("tool_calls", []))
    if recs and web_ok:  # the search worked but found no confident listing for this product
        matched = {r["doc_id"] for r in state.get("reconciliations", []) if r.get("match_method") not in (None, "none")}
        for r in recs:
            if r["doc_id"] not in matched:
                name = " ".join(r["title"].split()[:6]).rstrip(",;:&- ")
                out.append(f"No current US listing found for {name}; the price shown is the 2020 catalog price.")
    out += state.get("warnings", [])
    return list(dict.fromkeys(out))


def finalize_node(state: dict) -> dict:
    t0 = time.perf_counter()
    answer = state.get("answer_text") or "Sorry, something went wrong. Please try again."
    spoken = state.get("spoken_summary") or truncate_words(answer.split("\n")[0])
    recs = state.get("recommendations", []) if state.get("final_kind") == "answer" else []
    cites = state.get("citations", []) if recs else []
    ev = [*state.get("trace", [])]
    update: dict = {}
    searched = any(t["tool"] == "rag.search" and t["ok"] for t in state.get("tool_calls", []))
    follow_up_from_memory = (state.get("intent") or {}).get("task") == "follow_up" and not searched
    if recs and not follow_up_from_memory:  # memory for "which one is cheapest?"; a follow-up answered from memory must not narrow it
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
        model=model_name("default"), display=choose_display(state, recs),
        answer_lead=state.get("answer_lead", "") if recs else "", caveats=build_caveats(state, recs),
        follow_up=state.get("follow_up", "") if recs else "", total_latency_ms=round((time.perf_counter() - state["started_at"]) * 1000, 1),
    )
    try:
        write_run(result)
    except OSError:
        pass
    update["result"] = result.model_dump(mode="json")
    update["trace"] = tr
    return update
