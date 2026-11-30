"""finalize node: builds the AgentResult for every path and updates session memory. Owner: C (Leo37257).

Display (chosen in code): a block -> safety; chitchat, out of scope, a clarifying question, an apology, a guard
outage or "none fit" -> text; one recommendation -> single_product; a comparison -> comparison; else products.
`answer_text` is the lead plus one code-built line per product with its price and citations. The legacy
`intent` / `plan` / `critic` / `reconciliations` fields are filled by mapping, the new `router` / `strategy` /
`evidence` fields carry the structured hand-offs. Memory: the masked message and the spoken
summary join `history`; recommended products not shown before join `shown_products`.
"""
from __future__ import annotations

import time

from voice_commerce.agent import replies
from voice_commerce.agent.nodes._common import restore_names, trace, truncate_words
from voice_commerce.agent.nodes.answerer import build_caveats, build_citations, compose_answer_text
from voice_commerce.agent.nodes.planner import legacy_plan
from voice_commerce.agent.nodes.reconcile import legacy_reconciliations
from voice_commerce.agent.nodes.router import legacy_intent
from voice_commerce.llm.provider import model_name
from voice_commerce.logging_utils import write_run
from voice_commerce.schemas import (
    AgentResult,
    AnswerOutput,
    Evidence,
    Recommendation,
    RouterOutput,
    Strategy,
)

TEXT_KINDS = ("chitchat", "out_of_scope", "clarify", "apology", "guard_unavailable")


def _display(kind: str, r: RouterOutput | None, recs: list[Recommendation]) -> str:
    if kind == "blocked":
        return "safety"
    if kind in TEXT_KINDS or not recs:
        return "text"
    if len(recs) == 1:
        return "single_product"
    return "comparison" if r and r.task == "compare_products" else "products"


def _new_shown(state: dict, ev: Evidence, recs: list[Recommendation]) -> list[dict]:
    shown = state.get("shown_products") or []
    seen = {p["doc_id"] for p in shown}
    turn = max((p.get("shown_turn") or 0 for p in shown), default=0) + 1
    hits = {p.doc_id: p.hit for p in ev.products}
    return [{**hits[x.doc_id].model_dump(mode="json"), "shown_turn": turn, "shown_rank": x.rank}
            for x in recs if x.doc_id in hits and x.doc_id not in seen]


def _with_names(result: AgentResult, pii_map: dict[str, str]) -> AgentResult:
    """The reply to the shopper with their own names back (screen and voice); nothing else changes."""
    if not pii_map and "[" not in result.answer_text + result.spoken_summary:
        return result
    def r(t: str | None) -> str | None:
        return restore_names(t, pii_map) if t else t
    return result.model_copy(update={
        "answer_text": r(result.answer_text), "spoken_summary": r(result.spoken_summary), "answer_lead": r(result.answer_lead),
        "follow_up": r(result.follow_up), "caveats": [r(c) for c in result.caveats],
        "recommendations": [x.model_copy(update={"why": r(x.why)}) for x in result.recommendations]})


def finalize_node(state: dict) -> dict:
    t0 = time.perf_counter()
    kind = state.get("final_kind") or "answer"
    r = RouterOutput.model_validate(state["router"]) if state.get("router") else None
    s = Strategy.model_validate(state["strategy"]) if state.get("strategy") else None
    ev = Evidence.model_validate(state.get("evidence") or {})
    critic = state.get("critic") or {}
    recs: list[Recommendation] = []
    lead = follow_up = ""
    caveats: list[str] = []
    if kind == "answer" and state.get("answer"):
        a = AnswerOutput.model_validate(state["answer"])
        recs = [Recommendation.model_validate(x) for x in state.get("recommendations") or []]
        text = compose_answer_text(a, recs, ev) if recs else (a.lead or replies.APOLOGY)
        spoken = truncate_words(a.spoken or a.lead or text)
        lead = a.lead if recs else ""
        follow_up = (a.follow_up or "") if recs else ""
        caveats = build_caveats(ev, recs, r) if r else []
    else:
        text = state.get("answer_text") or replies.APOLOGY
        spoken = truncate_words(text)
    tr = trace(state, "finalize", t0, f"{kind}; {len(recs)} recommendation(s)")
    result = AgentResult(
        run_id=state["run_id"], session_id=state["session_id"], transcript=state.get("masked") or "",
        answer_text=text, spoken_summary=spoken, recommendations=recs, citations=build_citations(recs, ev) if recs else [],
        intent=legacy_intent(r) if r else None, plan=legacy_plan(s, state.get("tool_calls") or []) if s else None,
        tool_calls=state.get("tool_calls") or [], reconciliations=legacy_reconciliations(ev) if ev.products else [],
        safety=state.get("safety") or [], critic=critic.get("report"), trace=tr, prompts_used=state.get("prompts_used") or [],
        model=model_name("default"), total_latency_ms=round((time.perf_counter() - state["started_at"]) * 1000, 1),
        display=_display(kind, r, recs), answer_lead=lead, caveats=caveats, follow_up=follow_up,
        router=r, strategy=s, evidence=ev if (ev.products or ev.not_found) else None,
    )
    try:
        write_run(result)                  # the local log keeps the masked text
    except OSError:
        pass
    shown = _with_names(result, state.get("pii_map") or {})
    return {"result": shown.model_dump(mode="json"), "trace": tr,
            "history": [{"user": state.get("masked") or "", "assistant": spoken}], "shown_products": _new_shown(state, ev, recs)}
