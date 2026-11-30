"""Router node: what does the user want? Owner: C (Leo37257).

One structured LLM call (prompts/router.md) -> RouterOutput: the task, how the turn relates to the previous one,
the shown products it refers to, products it names, the complete list of needs (merged with earlier turns), extra
information asked for, a clarifying question, and a safety verdict. The router never decides how to search.

Code then checks what the model wrote (every rule is stated in the prompt): each `quote` must be the user's own
words, free-text fields are length-capped, `label` belongs to "other" needs only, and ids n1.. / p1.. are assigned
in code. Dropped items are recorded in the trace. `referenced_products` is an enum of the shown product ids in the
schema itself, so the model cannot name a product that was not shown.

Early exits: chitchat and out-of-scope get a fixed reply; a clarifying question or a block gets the router's own
sentence, which the output guard checks before it is shown. A failed LLM call ends the turn with an apology.
"""
from __future__ import annotations

import json
import time
from typing import Literal

from pydantic import Field, create_model

from voice_commerce.agent import replies
from voice_commerce.agent.guardrails.audit import log_decision
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import Constraints, Intent, RouterOutput, SafetyDecision

log = get_logger(__name__)
SHORT_FIELD = 80
LONG_FIELD = 300
_TASKS = {"find_products": "product_search", "compare_products": "product_comparison", "product_question": "product_question",
          "chitchat": "chitchat", "out_of_scope": "out_of_scope"}


def _norm(s: str) -> str:
    return " ".join((s or "").lower().split())


def router_schema(shown_ids: list[str]) -> type[RouterOutput]:
    """RouterOutput whose `referenced_products` can only hold the ids of products shown in this session."""
    if not shown_ids:
        return RouterOutput
    ids = Literal.__getitem__(tuple(dict.fromkeys(shown_ids)))
    return create_model("RouterOutputForTurn", __base__=RouterOutput,
                        referenced_products=(list[ids], Field(default_factory=list, description="doc_ids of products shown earlier.")))


def _cap(text: str | None, n: int, what: str, notes: list[str]) -> str | None:
    if text is not None and len(text) > n:
        notes.append(f"{what} cut to {n} characters")
        return text[:n]
    return text


def validate_router(out: RouterOutput, user_turns: list[str]) -> tuple[RouterOutput, list[str]]:
    """The model's output after the code checks the prompt states, and a note for everything dropped or changed."""
    notes: list[str] = []
    turns = [_norm(t) for t in user_turns]

    def quoted(q: str) -> bool:
        nq = _norm(q)
        return bool(nq) and any(nq in t for t in turns)

    needs = []
    for n in out.needs:
        if not quoted(n.quote):
            notes.append(f"need dropped: quote {n.quote!r} is not in the user's words")
            continue
        if n.label is not None and n.dimension != "other":
            notes.append(f"label {n.label!r} removed: labels are for 'other' needs only")
            n = n.model_copy(update={"label": None})
        n = n.model_copy(update={"value": _cap(n.value, SHORT_FIELD, "need value", notes) or "",
                                 "label": _cap(n.label, SHORT_FIELD, "need label", notes), "id": f"n{len(needs) + 1}"})
        needs.append(n)
    named = []
    for p in out.named_products:
        if not quoted(p.quote):
            notes.append(f"named product dropped: quote {p.quote!r} is not in the user's words")
            continue
        named.append(p.model_copy(update={"name": _cap(p.name, SHORT_FIELD, "product name", notes), "id": f"p{len(named) + 1}"}))
    asks = []
    for a in out.asks_for:
        if not quoted(a.quote):
            notes.append(f"asks_for {a.info} dropped: quote {a.quote!r} is not in the user's words")
            continue
        asks.append(a)
    safety = out.safety.model_copy(update={"reply": _cap(out.safety.reply, LONG_FIELD, "block reply", notes)})
    clean = RouterOutput.model_validate({**out.model_dump(), "needs": [n.model_dump() for n in needs],
                                         "named_products": [p.model_dump() for p in named], "asks_for": [a.model_dump() for a in asks],
                                         "clarification_question": _cap(out.clarification_question, LONG_FIELD, "clarifying question", notes),
                                         "safety": safety.model_dump()})
    return clean, notes


def legacy_intent(r: RouterOutput) -> Intent:
    """The old Intent shape, for consumers that still read AgentResult.intent (E's evaluation)."""
    c = Constraints()
    for n in r.needs:
        if n.dimension == "price" and n.number is not None and n.relation == "at_most":
            c.budget_max = n.number
        elif n.dimension == "price" and n.number is not None and n.relation == "at_least":
            c.budget_min = n.number
        elif n.dimension == "age" and n.number is not None:
            c.child_age_years = n.number
        elif n.dimension == "brand" and n.value:
            c.brand = n.value
        elif n.dimension == "product_type" and n.value:
            c.category = n.value
        if n.relation == "must_have" and n.dimension == "material" and n.value:
            c.materials.append(n.value)
        if n.relation == "must_not_have" and n.value:
            c.exclude.append(n.value)
        if n.dimension == "price" and n.relation == "lower_is_better":
            c.sort_preference = "cheapest"
        if n.dimension == "rating" and n.relation == "higher_is_better":
            c.sort_preference = "highest_rated"
    blocked = r.safety.verdict == "block"
    task = "unsafe" if blocked else "follow_up" if r.relation_to_previous == "about_shown_products" else _TASKS[r.task]
    return Intent(task=task, constraints=c, referenced_doc_ids=list(r.referenced_products),
                  needs_live_data=any(a.info in ("current_price", "availability", "other_stores_price") for a in r.asks_for),
                  clarification_needed=bool(r.clarification_question), clarification_question=r.clarification_question,
                  safety_flag=blocked, safety_reason=r.safety.reply if blocked else None)


def _short(title: str, words: int = 12) -> str:
    return " ".join((title or "").split()[:words])


def router_node(state: dict) -> dict:
    t0 = time.perf_counter()
    masked = state.get("masked") or ""
    history = state.get("history") or []
    shown = state.get("shown_products") or []
    shown_ids = [p["doc_id"] for p in shown]
    listing = [{"id": p["doc_id"], "title": _short(p.get("title", "")), "shown_in_turn": p.get("shown_turn"), "rank": p.get("shown_rank")}
               for p in shown]
    user = (f"<conversation_so_far>\n{json.dumps(history, ensure_ascii=False)}\n</conversation_so_far>\n"
            f"<shown_products>\n{json.dumps(listing, ensure_ascii=False)}\n</shown_products>\n"
            f"<message>\n{masked}\n</message>")
    ids: list[str] = []
    try:
        prompt, ids = system_prompt("router")
        raw = provider.structured(router_schema(shown_ids), prompt, user, "fast", node="router", prompt_id=ids[-1])
    except Exception as e:  # noqa: BLE001 - any LLM failure ends the turn with an apology
        log.warning("router LLM failed: %s", e)
        return {"final_kind": "apology", "answer_text": replies.APOLOGY, "reply_source": "template", "prompts_used": add_prompts(state, ids),
                "trace": trace(state, "router", t0, "LLM failed: apology", input=masked, degraded=e.__class__.__name__)}

    raw = RouterOutput.model_validate(raw.model_dump())
    notes: list[str] = []
    if any(r not in shown_ids for r in raw.referenced_products):
        notes.append("referenced products that were never shown removed")
        raw = raw.model_copy(update={"referenced_products": [r for r in raw.referenced_products if r in shown_ids]})
    out, more = validate_router(raw, [h.get("user", "") for h in history] + [masked])
    notes += more
    update: dict = {"router": out.model_dump(mode="json"), "prompts_used": add_prompts(state, ids)}
    if out.safety.verdict == "block":
        reply = out.safety.reply or replies.SAFE_REPLY
        d = SafetyDecision(stage="input", action="block", category=out.safety.category, reason=out.safety.reply or "router flagged the request",
                           safe_reply=reply, provider="llm")
        log_decision(d)
        update |= {"final_kind": "blocked", "answer_text": reply, "reply_source": "router" if out.safety.reply else "template",
                   "safety": [*state.get("safety", []), d.model_dump(mode="json")]}
        summary = f"block ({out.safety.category})"
    elif out.task == "chitchat":
        update |= {"final_kind": "chitchat", "answer_text": replies.CHITCHAT, "reply_source": "template"}
        summary = "chitchat"
    elif out.task == "out_of_scope":
        update |= {"final_kind": "out_of_scope", "answer_text": replies.OUT_OF_SCOPE, "reply_source": "template"}
        summary = "out of scope"
    elif out.clarification_question:
        update |= {"final_kind": "clarify", "answer_text": out.clarification_question, "reply_source": "router"}
        summary = "asks a clarifying question"
    else:
        update |= {"final_kind": "answer"}
        summary = f"{out.task}; {len(out.needs)} need(s)" + (f"; asks for {', '.join(a.info for a in out.asks_for)}" if out.asks_for else "")
    update["trace"] = trace(state, "router", t0, summary, input=masked, dropped=notes, router=update["router"])
    return update
