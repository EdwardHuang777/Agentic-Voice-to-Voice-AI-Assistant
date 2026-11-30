"""output_guard node: LLM-written text is checked before the shopper sees it. Owner: C (Leo37257).

Checked: a reply the router wrote (clarifying question, block explanation), or the answerer's lead, spoken summary,
card sentences and follow-up when an LLM wrote them. Fixed templates and code-built text are not checked (they
were reviewed when written). Order: the deterministic secret / system-prompt echo rule, then ProofAgent
`check_reply`. A block (BLOCK, or ProofAgent's NEEDS_REVIEW verdict: no human reviews it) replaces the text, except
a review that found no risk and only flags a data category going to an external destination (e.g. child data: "for
your six-year-old"): the reply goes back to the shopper who said it, so it is allowed and the rule is logged. Otherwise a router reply becomes the safe reply; an answer keeps its cards
(built from evidence) and gets the plain sentence naming the top card. ProofAgent unavailable (no answer) -> "please try again".
"""
from __future__ import annotations

import time

from voice_commerce.agent import replies
from voice_commerce.agent.guardrails import policies
from voice_commerce.agent.guardrails.audit import log_decision
from voice_commerce.agent.guardrails.proofagent import get_proofagent
from voice_commerce.agent.nodes._common import trace
from voice_commerce.agent.nodes.answerer import plain_lead
from voice_commerce.schemas import AnswerOutput, Recommendation, SafetyDecision


def _decision(action: str, provider: str, reason: str | None = None) -> dict:
    d = SafetyDecision(stage="output", action=action, category="unsafe_output" if action == "block" else None, reason=reason, provider=provider)
    log_decision(d)
    return d.model_dump(mode="json")


def _verdict(text: str) -> tuple[str, str, str | None]:
    """(action, provider, reason): block / unavailable / allow."""
    if policies.SECRET_ECHO.search(text):
        return "block", "rules", "reply echoes a secret or the system prompt"
    check = get_proofagent().check("check_reply", text)
    if check.data_flow_review_only:
        return "allow", "proofagent_nano", f"review rule {', '.join(check.review_rules)} with no risk: the reply goes to the shopper"
    if check.action in ("BLOCK", "NEEDS_REVIEW"):
        return "block", "proofagent_nano", check.reason
    if check.action == "UNAVAILABLE":
        return "unavailable", "proofagent_nano", check.reason
    return "allow", "proofagent_nano", None


def output_guard_node(state: dict) -> dict:
    t0 = time.perf_counter()
    safety = list(state.get("safety", []))
    kind = state.get("final_kind")
    if kind in ("clarify", "blocked", "chitchat", "out_of_scope"):
        if state.get("reply_source") != "router":
            return {"trace": trace(state, "output_guard", t0, "fixed reply: not checked")}
        action, provider, reason = _verdict(state.get("answer_text", ""))
        if action == "allow":
            safety.append(_decision("allow", provider, reason))
            return {"safety": safety, "trace": trace(state, "output_guard", t0, "router reply allowed")}
        if action == "unavailable":
            safety.append(_decision("caution", provider, reason))
            return {"final_kind": "guard_unavailable", "answer_text": replies.GUARD_UNAVAILABLE, "safety": safety,
                    "trace": trace(state, "output_guard", t0, "ProofAgent unavailable: turn rejected")}
        safety.append(_decision("block", provider, reason))
        fallback = {"chitchat": replies.CHITCHAT, "out_of_scope": replies.OUT_OF_SCOPE}.get(kind, replies.SAFE_REPLY)
        return {"answer_text": fallback, "reply_source": "template", "safety": safety,
                "trace": trace(state, "output_guard", t0, f"router reply blocked ({provider}): safe reply")}

    if not state.get("answer"):
        return {"trace": trace(state, "output_guard", t0, "nothing to check")}
    a = AnswerOutput.model_validate(state["answer"])
    recs = list(state.get("recommendations") or [])
    parts = [r.get("why", "") for r in recs if r.get("why")]
    if state.get("lead_source") == "llm":
        parts = [a.lead, a.spoken, a.follow_up or "", *parts]
    text = "\n".join(p for p in parts if p)
    if not text:
        return {"trace": trace(state, "output_guard", t0, "code-built text only: not checked")}
    action, provider, reason = _verdict(text)
    if action == "allow":
        safety.append(_decision("allow", provider, reason))
        return {"safety": safety, "trace": trace(state, "output_guard", t0, "allow" + (f" ({reason})" if reason else ""))}
    if action == "unavailable":
        safety.append(_decision("caution", provider, reason))
        return {"final_kind": "guard_unavailable", "answer_text": replies.GUARD_UNAVAILABLE, "recommendations": [], "safety": safety,
                "trace": trace(state, "output_guard", t0, "ProofAgent unavailable: turn rejected")}
    lead = plain_lead([Recommendation.model_validate(x) for x in recs])
    safety.append(_decision("block", provider, reason))
    return {"answer": a.model_copy(update={"lead": lead, "spoken": lead, "follow_up": None}).model_dump(), "lead_source": "code",
            "recommendations": [{**r, "why": ""} for r in recs], "safety": safety,
            "trace": trace(state, "output_guard", t0, f"answer text blocked ({provider}): plain sentence, cards kept")}
