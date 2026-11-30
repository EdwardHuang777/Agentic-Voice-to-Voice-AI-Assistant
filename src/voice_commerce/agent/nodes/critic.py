"""Critic node: is every recommendation allowed, and is every sentence backed by the evidence? Owner: C (Leo37257).

Input (and nothing else): the shopper's masked message, the router's request, the evidence, and the answerer's
user-facing output. Never the planner's rationale, the reconcile reasons or an earlier round's problems.

1. Must-satisfy needs, strictly (code for structured fields): price, age, rating, brand, material, product type are
   compared with the product's fields; `not_met` or `unknown` removes the pick. "Other" must needs (e.g. "no
   batteries"), and a product type the category and title do not show, are judged by the LLM; `not_met` or
   `unknown` removes the pick too. The quote stands in for an empty value only for a brand. Every pick removed -> none fit,
   and the lead says which requirement could not be confirmed.
2. Two independent structured LLM checks in parallel (prompts/critic.md): problems, each quoting the answer exactly,
   with a type and, for contradictions and wrong numbers, the evidence field and its value; plus a status per
   product and need. Code drops problems whose quote is not in the answer, whose pointer does not exist, or whose
   copied value is not what the evidence holds; then keeps only problems both checks raised (overlapping quotes)
   and calls a need met only if both say so. (Measured on Haiku: a single check raised false problems in most turns.)
3. Problems of a triggering type, or a removed pick -> one revision by the answerer with those problems; still
   failing -> fallback D: the cards stay (built from evidence), the text becomes a neutral sentence. A missing
   safety note adds the fixed note to the caveats instead. A failed LLM call -> code checks only, neutral text.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

from voice_commerce.agent import replies
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace
from voice_commerce.agent.nodes.answerer import build_recommendations, short_title
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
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
    """need id -> met / not_met / unknown / defer, for the must needs code can check against structured product fields.
    `defer`: a product type the category and title do not show; the critic's LLM checks decide it."""
    out: dict[str, str] = {}
    for n in needs:
        if n.strength != "must" or n.dimension not in STRUCTURED:
            continue
        status = "unknown"
        if n.dimension == "brand" and not n.value:
            n = n.model_copy(update={"value": n.quote})   # a brand is the user's own words; other quotes are not values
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
        elif n.dimension == "product_type":
            words = set(_norm(f"{hit.category or ''} {hit.title or ''}").split())
            want = _norm(n.value).split()
            status = "met" if want and all(w in words or w.rstrip("s") in words or f"{w}s" in words for w in want) else "defer"
        out[n.id] = status
    return out


def _field_text(a: AnswerOutput, where: str, product: str | None) -> str:
    if where == "card_why":
        return " ".join(p.why for p in a.picks if product is None or p.product == product)
    return {"lead": a.lead, "spoken": a.spoken, "follow_up": a.follow_up or ""}[where]


_MISSING = object()


def _pointed_value(pointer: str | None, ev: Evidence):
    """The evidence value a problem points at ('<doc_id>.<field>' or a W id), or _MISSING."""
    if not pointer:
        return _MISSING
    w = next((x for x in ev.live if x.cite_id == pointer), None)
    if w is not None:
        return w.price
    doc, _, fld = pointer.partition(".")
    hit = next((x.hit for x in ev.products if x.doc_id == doc), None)
    if hit is None or fld not in ProductHit.model_fields:
        return _MISSING
    return getattr(hit, fld)


def _same_value(claimed: str | None, actual) -> bool:
    """Did the critic copy the evidence value correctly? (structured comparison with the evidence field)"""
    if claimed is None or actual is None:
        return False
    if isinstance(actual, bool):
        return _norm(claimed) == _norm(str(actual))
    if isinstance(actual, (int, float)):
        try:
            return abs(float(claimed.replace("$", "").replace(",", "").strip()) - float(actual)) < 0.011
        except ValueError:
            return False
    text = " ".join(actual) if isinstance(actual, list) else str(actual)
    return bool(_norm(claimed)) and _norm(claimed) in _norm(text)


def _product_numbers(doc: str | None, ev: Evidence) -> list[float]:
    """Every structured number the evidence holds for a product (or for all products): prices, live prices,
    rating, rating count, piece count, size, age bounds."""
    out: list[float] = []
    for p in ev.products:
        if doc and p.doc_id != doc:
            continue
        h = p.hit
        out += [v for v in (h.price, h.price_per_oz, h.price_per_piece, h.rating, h.rating_count, h.unit_count, h.size_oz,
                            h.age_min_years, h.age_max_years) if v is not None]
    out += [w.price for w in ev.live if w.price is not None and w.match in ("sku", "same_product") and (not doc or w.product == doc)]
    return [float(v) for v in out]


def _stated_value_in_evidence(p: CriticProblem, ev: Evidence) -> bool:
    """A "wrong number" whose stated value is one the evidence holds for that product is not wrong."""
    try:
        stated = float((p.answer_value or "").replace("$", "").replace(",", "").strip())
    except ValueError:
        return False
    doc = p.product or (p.evidence.split(".", 1)[0] if p.evidence and "." in p.evidence else None)
    if doc is None and p.evidence:
        doc = next((w.product for w in ev.live if w.cite_id == p.evidence), None)
    return any(abs(stated - v) < 0.011 for v in _product_numbers(doc, ev))


def _span(problem: CriticProblem, a: AnswerOutput) -> tuple[str, int, int] | None:
    """Where a (validated) quote sits in its answer field: (field key, start, end) in the normalized text."""
    text = _norm(_field_text(a, problem.where, problem.product))
    q = _norm(problem.quote)
    i = text.find(q)
    return None if i < 0 else (f"{problem.where}:{problem.product or ''}", i, i + len(q))


def agree(first: CriticOutput, second: CriticOutput, a: AnswerOutput) -> CriticOutput:
    """Keep the problems both independent checks raised (their quotes overlap in the same answer field); a need is
    met only if both say met, not met if either says so, else unknown."""
    spans = [s for s in (_span(p, a) for p in second.problems) if s]
    problems = []
    for p in first.problems:
        s = _span(p, a)
        if s and any(k == s[0] and b0 < s[2] and s[1] < b1 for k, b0, b1 in spans):
            problems.append(p)
    statuses: dict[tuple[str, str], list[str]] = {}
    for c in [*first.needs_check, *second.needs_check]:
        statuses.setdefault((c.product, c.need), []).append(c.status)
    checks = []
    for (prod, need), sts in statuses.items():
        status = "not_met" if "not_met" in sts else "met" if sts == ["met", "met"] else "unknown"
        checks.append(NeedCheck(product=prod, need=need, status=status))
    return CriticOutput(problems=problems, needs_check=checks)


def validate_problems(out: CriticOutput, a: AnswerOutput, ev: Evidence, notes: list[str]) -> tuple[CriticOutput, list[str]]:
    """Drop problems whose quote is not in the answer field they name, or whose evidence pointer does not exist."""
    dropped: list[str] = []
    keep = []
    for p in out.problems:
        if _norm(p.quote) not in _norm(_field_text(a, p.where, p.product)) or not _norm(p.quote):
            dropped.append(f"problem dropped: quote {p.quote!r} is not in the {p.where}")
            continue
        if p.type in NEEDS_POINTER:
            actual = _pointed_value(p.evidence, ev)
            if actual is _MISSING:
                dropped.append(f"problem dropped: {p.type} without a valid evidence pointer ({p.evidence!r})")
                continue
            if not _same_value(p.evidence_value, actual):
                dropped.append(f"problem dropped: evidence_value {p.evidence_value!r} is not what {p.evidence} holds")
                continue
            if p.type == "wrong_number" and _stated_value_in_evidence(p, ev):
                dropped.append(f"problem dropped: answer_value {p.answer_value!r} is a value the evidence holds")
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


def _superlative_pick(r: RouterOutput, recs: list[Recommendation], ev: Evidence) -> Recommendation | None:
    """For "which one is cheapest / best rated?" about shown products: the card of the right answer, compared over
    every referenced product in the evidence (price as a card would show it, live when matched). None when the
    question is not such a comparison or no value is known."""
    if r.relation_to_previous != "about_shown_products" or not recs:
        return None
    n = next((x for x in r.needs if x.relation in ("lower_is_better", "higher_is_better") and x.dimension in ("price", "rating")), None)
    if n is None:
        return None
    pool = [p.doc_id for p in ev.products if p.found_for == "referenced" or p.doc_id in r.referenced_products]
    cards = {x.doc_id: x for x in recs}
    for d in pool:
        if d not in cards:
            cards.update({c.doc_id: c for c in build_recommendations(AnswerOutput(outcome="answer_question", picks=[AnswerPick(product=d)]), ev, bool(ev.live))})
    values = {d: (c.price if n.dimension == "price" else c.rating) for d, c in cards.items()}
    known = {d: v for d, v in values.items() if v is not None}
    if not known:
        return None
    best = (min if n.relation == "lower_is_better" else max)(known.values())
    if values.get(recs[0].doc_id) == best:
        return recs[0]                   # the answer's own top pick is (one of) the winners
    winner = next(d for d, v in known.items() if v == best)
    return cards[winner].model_copy(update={"rank": 1, "why": ""})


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
    raw = provider.structured(CriticOutput, prompt, user, "fast",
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
    deferred: set[tuple[str, str]] = set()   # (product, need): a product type code could not see; the LLM checks decide
    for rec in recs:
        for nid, st in check_must_needs(rec, hits[rec.doc_id], r.needs).items():
            if st == "defer":
                deferred.add((rec.doc_id, nid))
            elif st != "met":
                removed.setdefault(rec.doc_id, []).append(nid)
                notes.append(f"{rec.doc_id}: must need {nid} is {st}")
    ids: list[str] = []
    degraded = None
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:   # two independent checks; a problem counts if both raise it
            (first, ids), (second, _) = pool.map(lambda _: _llm_check(state, r, ev, a, recs), range(2))
        first, _ = validate_problems(first, a, ev, notes)
        second, _ = validate_problems(second, a, ev, [])
        out = agree(first, second, a)
        notes.append(f"independent checks raised {len(first.problems)} and {len(second.problems)} problem(s); {len(out.problems)} agreed")
    except Exception as e:  # noqa: BLE001 - any LLM failure: code checks only, neutral text
        log.warning("critic LLM failed, code checks only: %s", e)
        out, degraded = CriticOutput(), e.__class__.__name__
    checked = {(c.product, c.need): c.status for c in out.needs_check}
    for rec in recs:
        for n in r.needs:
            if n.strength == "must" and (n.dimension not in STRUCTURED or (rec.doc_id, n.id) in deferred):
                st = checked.get((rec.doc_id, n.id), "unknown")
                if st != "met":
                    removed.setdefault(rec.doc_id, []).append(n.id)
                    notes.append(f"{rec.doc_id}: must need {n.id} ({n.label or n.value}) is {st}")

    caveats: list[str] = []
    if r.relation_to_previous == "about_shown_products" and r.task in ("product_question", "compare_products") and removed:
        # The shopper asks about products already shown (e.g. their current price): keep them, say what they miss.
        for d, ns in removed.items():
            rec = next(x for x in recs if x.doc_id == d)
            caveats.append(f"{short_title(rec.title, rec.brand, 6)} doesn't meet: {', '.join(needs[i].quote for i in ns if i in needs)}.")
        notes.append("question about shown products: unmet must needs reported as caveats, not removed")
        removed = {}
    kept = [x for x in recs if x.doc_id not in removed]
    best = _superlative_pick(r, kept, ev)
    replaced = False
    if best:
        if best.doc_id != kept[0].doc_id:   # wrong winner: the right card replaces it, the text becomes neutral
            notes.append(f"top pick {kept[0].doc_id} replaced by the real winner {best.doc_id}")
            replaced = True
        kept = [best]                        # "which one is cheapest?" has one answer
    caveats += [replies.HAZARD_NOTES[p.hazard] for p in out.problems if p.type == "missing_safety_note" and p.hazard]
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
        lead = replies.neutral_lead(len(kept), r.needs, r.task)
        update |= {"recommendations": [x.model_dump(mode="json") for x in kept], "lead_source": "code",
                   "answer": a.model_copy(update={"lead": lead, "spoken": lead, "follow_up": None}).model_dump()}
        verdict = "pass"
        summary = "LLM check failed: code checks only, neutral text"
    elif replaced:
        lead = replies.neutral_lead(1, r.needs, r.task)
        update |= {"recommendations": [x.model_dump(mode="json") for x in kept], "lead_source": "code",
                   "answer": a.model_copy(update={"picks": [AnswerPick(product=kept[0].doc_id)], "lead": lead, "spoken": lead, "follow_up": None}).model_dump()}
        verdict = "pass"
        summary = "wrong top pick replaced in code: neutral text"
    elif (triggered or removed) and state.get("revise_count", 0) < 1:
        feedback = [p.model_dump(mode="json") for p in triggered]
        feedback += [{"type": "must_need_not_met", "product": d, "need": i} for d, ns in removed.items() for i in ns]
        update |= {"feedback": feedback, "revise_count": 1, "recommendations": [x.model_dump(mode="json") for x in kept]}
        verdict = "revise"
        summary = f"revise: {len(triggered)} problem(s), {len(removed)} pick(s) removed"
    elif triggered or removed:
        named = {p.product for p in triggered if p.where == "card_why"}
        lead = replies.neutral_lead(len(kept), r.needs, r.task)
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
