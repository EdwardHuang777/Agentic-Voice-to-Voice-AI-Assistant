"""input_guard / output_guard graph nodes. Owner: C (Leo37257). They call agent.guardrails, append to `safety`, route on `action`."""
from __future__ import annotations

import time

from voice_commerce.agent.guardrails import check_input, check_output, policies
from voice_commerce.agent.guardrails.output_guard import required_warnings
from voice_commerce.agent.nodes._common import trace, truncate_words
from voice_commerce.agent.nodes.answerer import build_outputs, draft_update, select_evidence, template_answer


def input_guard_node(state: dict) -> dict:
    t0 = time.perf_counter()
    d = check_input(state["transcript"])
    update: dict = {"safety": [*state.get("safety", []), d.model_dump(mode="json")], "query": state["transcript"]}
    if d.category == "pii":
        update["query"] = policies.mask_pii(state["transcript"])  # no PII reaches the LLM prompts or web.search
    if d.action == "block":
        update |= {"final_kind": "blocked", "answer_text": d.safe_reply or policies.safe_reply(d.category)}
    update["trace"] = trace(state, "input_guard", t0, f"{d.action}" + (f" ({d.category}: {d.reason})" if d.category else ""), decision=d.model_dump(mode="json"))
    return update


def after_input_guard(state: dict) -> str:
    return "finalize" if state.get("final_kind") == "blocked" else "router"


def output_guard_node(state: dict) -> dict:
    t0 = time.perf_counter()
    evidence_hits = select_evidence(state)
    age = ((state.get("intent") or {}).get("constraints") or {}).get("child_age_years")
    evidence = [*evidence_hits, *state.get("web_results", []), *([{"child_age_years": age}] if age is not None else [])]
    text, spoken = state.get("answer_text", ""), state.get("spoken_summary", "")
    d = check_output(text + "\n" + state.get("answer_lead", ""), spoken, evidence)  # the lead is on screen too
    update: dict = {"safety": [*state.get("safety", []), d.model_dump(mode="json")], "guard_loop": False}

    if d.action == "block" and state.get("final_kind") == "answer":
        if state.get("guard_revise_count", 0) < 1:
            update |= {"guard_revise_count": 1, "guard_loop": True,
                       "feedback": f"Policy problem: {d.reason}. Remove it; state only what the listings say."}
            update["trace"] = trace(state, "output_guard", t0, f"block ({d.category}): revising once", decision=d.model_dump(mode="json"))
            return update
        draft = template_answer(state, evidence_hits)
        d2 = check_output(draft.answer_text + "\n" + draft.answer_lead, draft.spoken_summary, evidence)
        update["safety"].append(d2.model_dump(mode="json"))
        if d2.action == "block":
            update |= {"answer_text": d.safe_reply, "spoken_summary": truncate_words(d.safe_reply or ""), "answer_lead": "", "follow_up": "", "recommendations": [], "citations": [], "final_kind": "blocked"}
            update["trace"] = trace(state, "output_guard", t0, f"block ({d.category}); template also blocked, safe reply", decision=d.model_dump(mode="json"))
            return update
        recs, cites = build_outputs(state, evidence_hits, draft)
        update |= draft_update(draft, recs, cites)
        text = draft.answer_text
        d = d2

    extra: list[str] = []
    if state.get("final_kind") == "answer":
        extra += required_warnings(text, evidence)
    if any(s.get("category") == "product_safety" for s in state.get("safety", [])) and state.get("final_kind") in ("answer", "no_results"):
        extra.append(policies.PRODUCT_SAFETY_CAUTION)
    if extra:
        update["answer_text"] = text + "\n\n" + "\n".join(extra)
        update["warnings"] = extra  # also shown as caveats
    update["trace"] = trace(state, "output_guard", t0, d.action + (f" ({d.category})" if d.category else "") + (f"; added {len(extra)} warning(s)" if extra else ""), decision=d.model_dump(mode="json"))
    return update


def after_output_guard(state: dict) -> str:
    return "answerer" if state.get("guard_loop") else "finalize"
