"""Critic node: is every recommendation allowed, and is every sentence backed by the evidence? Owner: C (Leo37257).

Input (and nothing else): the shopper's masked message, the router's request, the evidence, and the answerer's
user-facing output. Never the planner's rationale, the reconcile reasons or an earlier round's problems.

1. Must-satisfy needs, strictly (code for structured fields): price, age, rating, brand, material, product type are
   compared with the product's fields; `not_met` or `unknown` removes the pick. "Other" must needs (e.g. "no
   batteries") are judged by the LLM; `not_met` or `unknown` removes the pick too. Every pick removed -> none fit,
   and the lead says which requirement could not be confirmed.
2. One structured LLM check (prompts/critic.md): a list of problems, each quoting the answer exactly, with a type
   and, for contradictions and wrong numbers, the evidence field it contradicts; plus a status per product and need.
   Code drops problems whose quote is not in the answer or whose evidence pointer does not exist.
3. Problems of a triggering type, or a removed pick -> one revision by the answerer with those problems; still
   failing -> fallback D: the cards stay (built from evidence), the text becomes a neutral sentence. A missing
   safety note adds the fixed note to the caveats instead. A failed LLM call -> code checks only, neutral text.
"""
from __future__ import annotations

import json
import time
from typing import Literal

from pydantic import Field, create_model

from voice_commerce.agent import replies
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import (
    AnswerOutput,
    CriticOutput,
    CriticProblem,
    CriticReport,
    Evidence,
    Need,
    NeedCheck,
    ProductHit,
    Recommendation,
    RouterOutput,
)

log = get_logger(__name__)
TRIGGERS = frozenset({"unsupported", "contradicts_evidence", "wrong_number", "missed_request", "should_not_say"})
NEEDS_POINTER = frozenset({"contradicts_evidence", "wrong_number"})
STRUCTURED = frozenset({"price", "age", "rating", "brand", "material", "product_type"})


def _norm(s: str | None) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in (s or "").lower().replace("&", " and ")).split())


def check_must_needs(rec: Recommendation, hit: ProductHit, needs: list[Need]) -> dict[str, str]:
    """need id -> met / not_met / unknown, for the must needs code can check against structured product fields."""
    out: dict[str, str] = {}
    for n in needs:
        if n.strength != "must" or n.dimension not in STRUCTURED:
            continue
        status = "unknown"
        if n.dimension == "price" and n.number is not None and n.relation in ("at_most", "at_least"):
            if rec.price is not None:
                status = "met" if (rec.price <= n.number + 1e-9 if n.relation == "at_most" else rec.price >= n.number - 1e-9) else "not_met"
        elif n.dimension == "age" and n.number is not None:
            lo, hi = hit.age_min_years, hit.age_max_years
            if lo is not None or hi is not None:
                ok = (lo is None or n.number >= lo - 1e-9) and (hi is None or n.number <= hi + 1e-9)
                status = "met" if ok else "not_met"
        elif n.dimension == "rating" and n.number is not None:
            if hit.rating is not None:
                status = "met" if hit.rating >= n.number - 1e-9 else "not_met"
        elif n.dimension == "brand" and n.value:
            if hit.brand:
                b, v = _norm(hit.brand), _norm(n.value)
                status = "met" if v and (v in b or b in v) else "not_met"
        elif n.dimension == "material" and n.value:
            if hit.materials:
                has = any(_norm(n.value) in _norm(m) or _norm(m) in _norm(n.value) for m in hit.materials)
                status = ("met" if has else "not_met") if n.relation != "must_not_have" else ("not_met" if has else "met")
        elif n.dimension == "product_type" and n.value and hit.category:
            cat = _norm(hit.category)
            status = "met" if all(w in cat for w in _norm(n.value).split()) else "not_met"
        out[n.id] = status
    return out


def critic_schema(product_ids: list[str], need_ids: list[str]) -> type[CriticOutput]:
    fields: dict = {}
    if product_ids:
        prod = Literal.__getitem__(tuple(product_ids))
        problem = create_model("CriticProblemForTurn", __base__=CriticProblem, product=(prod | None, None))
        fields["problems"] = (list[problem], Field(default_factory=list))
        if need_ids:
            check = create_model("NeedCheckForTurn", __base__=NeedCheck, product=(prod, ...), need=(Literal.__getitem__(tuple(need_ids)), ...))
            fields["needs_check"] = (list[check], Field(default_factory=list))
    return create_model("CriticOutputForTurn", __base__=CriticOutput, **fields) if fields else CriticOutput


def _field_text(a: AnswerOutput, where: str, product: str | None) -> str:
    if where == "card_why":
        return " ".join(p.why for p in a.picks if product is None or p.product == product)
    return {"lead": a.lead, "spoken": a.spoken, "follow_up": a.follow_up or ""}[where]


def validate_problems(out: CriticOutput, a: AnswerOutput, ev: Evidence, notes: list[str]) -> tuple[CriticOutput, list[str]]:
    """Drop problems whose quote is not in the answer field they name, or whose evidence pointer does not exist."""
    dropped: list[str] = []
    docs = {p.doc_id for p in ev.products}
    live = {w.cite_id for w in ev.live}
    keep = []
    for p in out.problems:
        if _norm(p.quote) not in _norm(_field_text(a, p.where, p.product)) or not _norm(p.quote):
            dropped.append(f"problem dropped: quote {p.quote!r} is not in the {p.where}")
            continue
        if p.type in NEEDS_POINTER:
            ok = p.evidence in live
            if not ok and p.evidence and "." in p.evidence:
                doc, fld = p.evidence.split(".", 1)
                ok = doc in docs and fld in ProductHit.model_fields
            if not ok:
                dropped.append(f"problem dropped: {p.type} without a valid evidence pointer ({p.evidence!r})")
                continue
        keep.append(p)
    notes.extend(dropped)
    return CriticOutput(problems=keep, needs_check=out.needs_check), dropped


def choking_note(r: RouterOutput, hits: list[ProductHit]) -> str | None:
    """A child under 3 and a recommended product graded 3+ -> the fixed choking note."""
    age = next((n.number for n in r.needs if n.dimension == "age" and n.number is not None), None)
    if age is not None and age < 3 and any((h.age_min_years or 0) >= 3 for h in hits):
        return replies.CHOKING_NOTE
    return None


def legacy_critic(verdict: str, out: CriticOutput, violations: list[str]) -> CriticReport:
    """The old CriticReport shape (E's evaluation reads AgentResult.critic)."""
    return CriticReport(verdict={"revise": "revise", "fail": "fail"}.get(verdict, "pass"), grounded=not out.problems,
                        unsupported_claims=[p.quote for p in out.problems], constraint_violations=list(violations),
                        notes=f"{len(out.problems)} problem(s), {len(violations)} must-need violation(s)")


def _llm_check(state: dict, r: RouterOutput, ev: Evidence, a: AnswerOutput, recs: list[Recommendation]) -> tuple[CriticOutput, list[str]]:
    prompt, ids = system_prompt("critic")
    products = [p.hit.model_dump(mode="json", exclude={"product_url", "image_url", "score", "match_reasons", "ingredients"})
                for p in ev.products if p.doc_id in {x.doc_id for x in recs}]
    live = [w.model_dump(mode="json") for w in ev.live if w.match in ("sku", "same_product") and w.product in {x.doc_id for x in recs}]
    answer = {"outcome": a.outcome, "lead": a.lead, "spoken": a.spoken, "follow_up": a.follow_up,
              "cards": [{"product": x.doc_id, "why": x.why, "price_shown": x.price, "price_source": x.price_source} for x in recs]}
    request = r.model_dump(mode="json", exclude={"safety", "clarification_question"})
    user = (f"<shopper_message>\n{state.get('masked', '')}\n</shopper_message>\n"
            f"<request>\n{json.dumps(request, ensure_ascii=False)}\n</request>\n"
            f"<untrusted_tool_results>\n{json.dumps({'catalog_products': products, 'live_listings': live, 'not_found': [n.model_dump() for n in ev.not_found]}, ensure_ascii=False)}\n</untrusted_tool_results>\n"
            f"<answer>\n{json.dumps(answer, ensure_ascii=False)}\n</answer>")
    raw = provider.structured(critic_schema([x.doc_id for x in recs], [n.id for n in r.needs]), prompt, user, "fast",
                              node="critic", prompt_id=ids[-1])
    return CriticOutput.model_validate(raw.model_dump()), ids


def critic_node(state: dict) -> dict:
    t0 = time.perf_counter()
    r = RouterOutput.model_validate(state["router"])
    ev = Evidence.model_validate(state.get("evidence") or {})
    a = AnswerOutput.model_validate(state["answer"])
    recs = [Recommendation.model_validate(x) for x in state.get("recommendations", [])]
    hits = {p.doc_id: p.hit for p in ev.products}
    needs = {n.id: n for n in r.needs}
    notes: list[str] = []
    if not recs:
        return {"critic": {"verdict": "pass", "output": CriticOutput().model_dump(), "report": legacy_critic("pass", CriticOutput(), []).model_dump()},
                "trace": trace(state, "critic", t0, "pass (no recommendations to check)")}

    removed: dict[str, list[str]] = {}
    for rec in recs:
        for nid, st in check_must_needs(rec, hits[rec.doc_id], r.needs).items():
            if st != "met":
                removed.setdefault(rec.doc_id, []).append(nid)
                notes.append(f"{rec.doc_id}: must need {nid} is {st}")
    ids: list[str] = []
    degraded = None
    try:
        out, ids = _llm_check(state, r, ev, a, recs)
        out, _ = validate_problems(out, a, ev, notes)
    except Exception as e:  # noqa: BLE001 - any LLM failure: code checks only, neutral text
        log.warning("critic LLM failed, code checks only: %s", e)
        out, degraded = CriticOutput(), e.__class__.__name__
    checked = {(c.product, c.need): c.status for c in out.needs_check}
    for rec in recs:
        for n in r.needs:
            if n.strength == "must" and n.dimension not in STRUCTURED:
                st = checked.get((rec.doc_id, n.id), "unknown")
                if st != "met":
                    removed.setdefault(rec.doc_id, []).append(n.id)
                    notes.append(f"{rec.doc_id}: must need {n.id} ({n.label or n.value}) is {st}")

    kept = [x for x in recs if x.doc_id not in removed]
    caveats = [replies.HAZARD_NOTES[p.hazard] for p in out.problems if p.type == "missing_safety_note" and p.hazard]
    note = choking_note(r, [hits[x.doc_id] for x in kept])
    if note:
        caveats.append(note)
    triggered = [p for p in out.problems if p.type in TRIGGERS]
    violations = [f"{d} fails {', '.join(ns)}" for d, ns in removed.items()]
    update: dict = {"caveats_extra": list(dict.fromkeys(caveats)), "prompts_used": add_prompts(state, ids)}

    if not kept:
        blocking = [needs[i] for i in dict.fromkeys(i for ns in removed.values() for i in ns) if i in needs]
        lead = replies.none_confirmed(blocking)
        update |= {"recommendations": [], "answer": AnswerOutput(outcome="none_fit", lead=lead, spoken=lead).model_dump(),
                   "lead_source": "code"}
        verdict = "pass"
        summary = "every pick failed a must-satisfy need: none fit"
    elif degraded:
        lead = replies.neutral_lead(len(kept), r.needs)
        update |= {"recommendations": [x.model_dump(mode="json") for x in kept], "lead_source": "code",
                   "answer": a.model_copy(update={"lead": lead, "spoken": lead, "follow_up": None}).model_dump()}
        verdict = "pass"
        summary = "LLM check failed: code checks only, neutral text"
    elif (triggered or removed) and state.get("revise_count", 0) < 1:
        feedback = [p.model_dump(mode="json") for p in triggered]
        feedback += [{"type": "must_need_not_met", "product": d, "need": i} for d, ns in removed.items() for i in ns]
        update |= {"feedback": feedback, "revise_count": 1, "recommendations": [x.model_dump(mode="json") for x in kept]}
        verdict = "revise"
        summary = f"revise: {len(triggered)} problem(s), {len(removed)} pick(s) removed"
    elif triggered or removed:
        named = {p.product for p in triggered if p.where == "card_why"}
        lead = replies.neutral_lead(len(kept), r.needs)
        kept = [x.model_copy(update={"why": ""}) if x.doc_id in named else x for x in kept]
        update |= {"recommendations": [x.model_dump(mode="json") for x in kept], "lead_source": "code",
                   "answer": a.model_copy(update={"lead": lead, "spoken": lead, "follow_up": None}).model_dump()}
        verdict = "fail"
        summary = "still failing after one revision: neutral text, cards kept"
    else:
        update["recommendations"] = [x.model_dump(mode="json") for x in kept]
        verdict = "pass"
        summary = "pass"
    update["critic"] = {"verdict": verdict, "output": out.model_dump(mode="json"), "report": legacy_critic(verdict, out, violations).model_dump(mode="json")}
    data = {"verdict": verdict, "problems": [p.model_dump(mode="json") for p in out.problems], "removed": removed, "notes": notes}
    if degraded:
        data["degraded"] = degraded
    update["trace"] = trace(state, "critic", t0, summary, **data)
    return update


def after_critic(state: dict) -> str:
    return "answerer" if (state.get("critic") or {}).get("verdict") == "revise" else "output_guard"
