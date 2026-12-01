"""Answer / Critic node: which products to recommend, the words the shopper reads and hears, and the checks on
them. Owner: C (Leo37257). The assignment's "Answer/Critic" stage: the LLM writes, code verifies.

1. Answer: one structured LLM call (prompts/answerer.md) -> AnswerOutput: the outcome (recommend / none fit /
   answer a question), up to three picks from the evidence, the lead for the screen, the spoken summary and an
   optional follow-up. The text is free and natural; nothing in it is parsed or graded.
2. Critic (code, `verify`): picks must be in the evidence and meet the must needs (the retriever already removed
   products that fail; this is the second check); "which one is cheapest / best rated" is decided over every
   product asked about. A removed or replaced pick -> the text becomes a plain sentence naming the top card (the
   LLM's words might describe the wrong product). Cards, citations, the `answer_text` lines and the caveats
   (hazards, choking, unmet needs of shown products) are built in code from the evidence. No LLM judges the text at
   runtime: measured on Haiku, an LLM critic flagged 13 supported sentences for 1 real problem (docs/agent_redesign).

No evidence -> a fixed answer without an LLM call. A failed LLM call -> `fallback_answer`: the evidence products in
order with a plain sentence.
"""
from __future__ import annotations

import json
import re
import time

from voice_commerce.agent import replies
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace, truncate_words
from voice_commerce.agent.nodes.checks import check_must_needs, choking_note
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
    Citation,
    CriticReport,
    Evidence,
    Need,
    Recommendation,
    RouterOutput,
    Strategy,
)

log = get_logger(__name__)
MAX_PICKS = 3
LIVE_ASKS = ("current_price", "availability", "other_stores_price")
EVIDENCE_FIELDS = ("doc_id", "title", "brand", "category", "price", "price_per_piece", "price_per_oz", "unit_count", "rating",
                   "rating_count", "review_snippets", "materials", "age_range", "features_snippet")


def short_title(title: str, brand: str | None = None, max_words: int = 9) -> str:
    """Brand + the part of a catalog title before its first bracket or comma (Amazon titles run to 150 characters)."""
    t = re.split(r"\s[\(\[]|,|\s[-–]\s", title or "", maxsplit=1)[0].strip() or title
    b = (brand or "").strip()
    if b and not t.lower().startswith(b.lower()[:12]):
        t = f"{b} {t}"
    return " ".join(t.split()[:max_words]).rstrip(",;:&- ")


def highlights_for(materials: list[str], age_range: str | None) -> list[str]:
    """1-2 card phrases from catalog fields (never LLM text)."""
    mats = [m.strip() for m in materials if m and m.strip()]
    mats = [m for m in dict.fromkeys(mats) if not any(m != o and m.lower() in o.lower() for o in mats)]
    out = [m[0].upper() + m[1:] for m in mats[:2]]
    if len(out) < 2 and age_range:
        out.append(f"Ages {age_range}")
    return out


def _matched(ev: Evidence, doc_id: str):
    """The live listing a card shows: of the matched listings (already range-checked against the catalog price), the
    cheapest one with a price: "what is the current price?" is the lowest price the shopper can get. Listings without
    a price only count when no matched listing has one."""
    found = [w for w in ev.live if w.product == doc_id and w.match in ("sku", "same_product")]
    priced = [w for w in found if w.price is not None]
    return min(priced, key=lambda w: w.price) if priced else (found[0] if found else None)


def build_recommendations(a: AnswerOutput, ev: Evidence, wants_live: bool) -> list[Recommendation]:
    by_id = {p.doc_id: p for p in ev.products}
    picked = [p for p in dict.fromkeys(x.product for x in a.picks) if p in by_id][:MAX_PICKS]
    whys = {x.product: x.why for x in a.picks}
    recs = []
    for rank, doc in enumerate(picked, 1):
        h = by_id[doc].hit
        w = _matched(ev, doc) if wants_live else None
        live = w is not None and w.price is not None
        recs.append(Recommendation(
            rank=rank, doc_id=doc, sku=h.sku, title=h.title, brand=h.brand, price=w.price if live else h.price,
            price_source="catalog+live" if live else "catalog", catalog_price=h.price, live_price=w.price if live else None,
            live_url=w.url if w else None, availability=w.availability if w else None, price_per_oz=h.price_per_oz,
            price_per_piece=h.price_per_piece, rating=h.rating, rating_count=h.rating_count, materials=list(h.materials),
            age_range=h.age_range, highlights=highlights_for(list(h.materials), h.age_range), why=whys.get(doc, ""),
            citations=[doc] + ([w.cite_id] if w else [])))
    return recs


def build_citations(recs: list[Recommendation], ev: Evidence) -> list[Citation]:
    by_id = {p.doc_id: p for p in ev.products}
    live = {w.cite_id: w for w in ev.live}
    out: list[Citation] = []
    for r in recs:
        h = by_id[r.doc_id].hit
        out.append(Citation(cite_id=r.doc_id, kind="private", title=h.title, doc_id=r.doc_id, url=h.product_url))
    for r in recs:
        for cid in r.citations[1:]:
            w = live[cid]
            out.append(Citation(cite_id=cid, kind="web", title=f"{w.title} · {w.store}" if w.store else w.title, url=w.url))
    return out


def _price_text(r: Recommendation, store: str | None) -> str:
    if r.price is None:
        return "price unavailable"
    if r.price_source == "catalog+live":
        at = f" at {store}" if store else ""
        return f"${r.price:,.2f} live{at} (2020 catalog ${r.catalog_price:,.2f})" if r.catalog_price is not None else f"${r.price:,.2f} live{at}"
    return f"${r.price:,.2f} (2020 catalog)"


def compose_answer_text(a: AnswerOutput, recs: list[Recommendation], ev: Evidence | None = None) -> str:
    """The full answer: the lead, then one line per recommended product with its price and citations (code)."""
    stores = {w.cite_id: w.store for w in (ev.live if ev else [])}
    lines = [a.lead.strip()] if a.lead.strip() else []
    for r in recs:
        cites = " ".join(f"[{c}]" for c in r.citations)
        store = next((stores.get(c) for c in r.citations[1:]), None)
        why = f" — {r.why.strip()}" if r.why.strip() else ""
        lines.append(f"{r.rank}. **{short_title(r.title, r.brand)}**: {_price_text(r, store)} {cites}{why}")
    return "\n".join(lines)


def build_caveats(ev: Evidence, recs: list[Recommendation], r: RouterOutput) -> list[str]:
    """Short notes from what the agent knows (never LLM text): live vs catalog price, relaxed preferences, price
    checks that found nothing, unmet needs of products already shown, hazards, the choking note."""
    out: list[str] = []
    stores = {w.cite_id: w.store for w in ev.live}
    for rec in recs:
        if rec.price_source == "catalog+live" and rec.catalog_price is not None and rec.live_price != rec.catalog_price:
            store = next((stores.get(c) for c in rec.citations[1:]), None)
            out.append(f"Live price ${rec.live_price:,.2f}{f' at {store}' if store else ''}; the January 2020 catalog price was ${rec.catalog_price:,.2f}.")
    needs = {n.id: n for n in r.needs}
    relaxed = [t for t in (replies.shown(needs[i]) for i in ev.relaxed if i in needs) if t]
    if relaxed and recs:
        out.append(f"I couldn't find a match with every preference, so I left out: {', '.join(relaxed)}.")
    shown = {rec.doc_id: rec for rec in recs}
    named = {p.id: p.name for p in r.named_products}
    for nf in ev.not_found:
        if nf.task.startswith("price_check "):
            doc = nf.task.split(" ", 1)[1]
            if doc in shown:
                name = short_title(shown[doc].title, shown[doc].brand, 6)
                out.append(f"No current listing found for {name}; the price shown is the 2020 catalog price." if nf.reason == "no_results"
                           else f"The live price for {name} couldn't be checked; the price shown is the 2020 catalog price.")
        elif nf.task in named:
            out.append(f"I couldn't find {named[nf.task]} in our catalog.")
    by_id = {p.doc_id: p for p in ev.products}
    for rec in recs:
        p = by_id.get(rec.doc_id)
        if not p or not p.unmet:
            continue
        name = short_title(rec.title, rec.brand, 6)
        missed = [t for t in (replies.shown(needs[i]) for i in p.unmet if i in needs and i not in p.unconfirmed) if t]
        unsure = [t for t in (replies.shown(needs[i]) for i in p.unconfirmed if i in needs) if t]
        if missed:
            out.append(f"{name} doesn't meet: {', '.join(missed)}.")
        if unsure:
            out.append(f"I couldn't confirm that {name} meets: {', '.join(unsure)}.")
    out += [replies.HAZARD_NOTES[h] for rec in recs for h in (by_id[rec.doc_id].hazards if rec.doc_id in by_id else [])]
    note = choking_note(r, [by_id[x.doc_id].hit for x in recs if x.doc_id in by_id])
    if note:
        out.append(note)
    return list(dict.fromkeys(out))


def fallback_answer(ev: Evidence, r: RouterOutput) -> AnswerOutput:
    """No LLM: the evidence products in evidence order with a neutral sentence."""
    picks = [AnswerPick(product=p.doc_id) for p in ev.products[:MAX_PICKS]]
    if not picks:
        return _no_evidence_answer(ev, r)
    lead = plain_lead(build_recommendations(AnswerOutput(outcome="recommend", picks=picks), ev, False))
    return AnswerOutput(outcome="recommend", picks=picks, lead=lead, spoken=lead)


def _no_evidence_answer(ev: Evidence, r: RouterOutput) -> AnswerOutput:
    reasons = {n.reason for n in ev.not_found}
    needs = {n.id: n for n in r.needs}
    if ev.excluded:   # products were found, but none meets every must need
        blocking = [needs[i] for i in dict.fromkeys(i for ids in ev.excluded.values() for i in ids) if i in needs]
        lead = replies.none_confirmed(blocking)
    elif "tool_failed" in reasons:
        lead = replies.CATALOG_UNAVAILABLE   # an outage is not "we don't carry it"
    else:
        lead = replies.NOT_CARRIED if "low_relevance" in reasons else replies.no_match(r.needs)
    return AnswerOutput(outcome="none_fit", lead=lead, spoken=lead)


def _user_message(state: dict, r: RouterOutput, s: Strategy, ev: Evidence) -> str:
    products = [{k: v for k, v in p.hit.model_dump(mode="json").items() if k in EVIDENCE_FIELDS}
                | {"rating_source": "Amazon Reviews 2023" if p.hit.rating is not None else None} for p in ev.products]
    live = [w.model_dump(mode="json", include={"cite_id", "product", "price", "store", "availability"})
            for w in ev.live if w.match in ("sku", "same_product")]
    request = {"task": r.task, "relation_to_previous": r.relation_to_previous, "context": r.context,
               "needs": [n.model_dump(mode="json", exclude={"id"}) | {"id": n.id} for n in r.needs],
               "asks_for": [a.info for a in r.asks_for], "named_products": [p.model_dump(mode="json") for p in r.named_products],
               "criteria": list(s.criteria)}
    needs = {n.id: n for n in r.needs}
    excluded = sorted({i for ids in ev.excluded.values() for i in ids})
    notes = {"not_found": [n.model_dump(mode="json") for n in ev.not_found], "relaxed_needs": list(ev.relaxed),
             "products_removed_for": [{"need": i, "shopper_said": replies.shown(needs[i])} for i in excluded if i in needs],
             "products_removed": len(ev.excluded)}
    parts = [f"<question>\n{state.get('masked', '')}\n</question>",
             f"<request>\n{json.dumps(request, ensure_ascii=False)}\n</request>",
             f"<untrusted_tool_results>\n{json.dumps({'catalog_products': products, 'live_listings': live}, ensure_ascii=False)}\n</untrusted_tool_results>",
             f"<notes>\n{json.dumps(notes, ensure_ascii=False)}\n</notes>",
             f"<previous_turns>\n{json.dumps((state.get('history') or [])[-2:], ensure_ascii=False)}\n</previous_turns>"]
    return "\n".join(parts)


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
SMALL_COUNTS = 10            # "3 options", "two of them": counts up to this are always allowed
YEARS = (2020, 2023)         # the catalog snapshot and the ratings year


def _num(t: str) -> float | None:
    try:
        return float(t.replace(",", ""))
    except ValueError:
        return None


def allowed_numbers(ev: Evidence, needs: list[Need]) -> list[float]:
    """Every number the answer text may state: structured product fields and catalog text (titles, features, review
    excerpts, age ranges), live prices, the request's numbers, small counts and the two years; with the rounded forms
    a person says ("about $10" for $9.99). Months for ages ("18-month-old")."""
    vals: list[float] = [float(i) for i in range(SMALL_COUNTS + 1)] + [float(y) for y in YEARS]
    for p in ev.products:
        h = p.hit
        for v in (h.price, h.price_per_piece, h.price_per_oz, h.rating, h.rating_count, h.unit_count, h.size_oz):
            if v is not None:
                vals.append(float(v))
        for v in (h.age_min_years, h.age_max_years):
            if v is not None:
                vals += [float(v), float(v) * 12]
        for text in (h.title, h.age_range or "", h.features_snippet or "", *h.review_snippets):
            vals += [x for x in (_num(t) for t in _NUMBER.findall(text)) if x is not None]
    vals += [float(w.price) for w in ev.live if w.price is not None]
    for n in needs:
        if n.number is not None:
            vals += [float(n.number), float(n.number) * 12]
    return vals + [round(v) for v in vals] + [round(v, 1) for v in vals]


def numbers_not_in_evidence(text: str, ev: Evidence, needs: list[Need]) -> list[str]:
    """The numbers in a piece of answer text that appear nowhere in the evidence or the request. Only digits are read
    (the prompt asks for digits); the comparison is between numbers, not meanings."""
    allowed = allowed_numbers(ev, needs)
    out = []
    for t in _NUMBER.findall(text or ""):
        x = _num(t)
        if x is not None and not any(abs(x - a) <= 0.011 for a in allowed):
            out.append(t)
    return out


def check_numbers(a: AnswerOutput, recs: list[Recommendation], ev: Evidence, r: RouterOutput,
                  notes: list[str]) -> tuple[AnswerOutput, list[Recommendation], list[str]]:
    """Leo's grounding check on the text: a piece of text stating a number the evidence does not hold is replaced on
    its own (the lead by the plain sentence, the spoken summary by the lead, a card sentence cleared); the rest stays."""
    bad: list[str] = []
    def miss(field: str, text: str | None) -> bool:
        found = numbers_not_in_evidence(text or "", ev, r.needs)
        if found:
            bad.append(f"{field} states {', '.join(found)}, which is not in the evidence")
        return bool(found)
    upd: dict = {}
    lead_bad = miss("lead", a.lead)
    if lead_bad:
        upd |= {"lead": plain_lead(recs) if recs else replies.no_match(r.needs), "follow_up": None}
    elif miss("follow-up", a.follow_up):
        upd["follow_up"] = None
    if miss("spoken summary", a.spoken):
        upd["spoken"] = upd.get("lead", a.lead)
    elif lead_bad:
        upd["spoken"] = upd["lead"]
    recs = [x.model_copy(update={"why": ""}) if miss(f"card {x.doc_id}", x.why) else x for x in recs]
    notes += bad
    return (a.model_copy(update=upd) if upd else a), recs, bad


def plain_lead(recs: list[Recommendation], best: str | None = None) -> str:
    """The plain sentence used when code changed the picks (or the LLM failed or its text was blocked): it names the
    top card, so screen and voice still give the conclusion. Built from the card, never from LLM text."""
    if not recs:
        return "I couldn't find a good match in our catalog."
    top = recs[0]
    name = short_title(top.title, top.brand, 8)
    price = f", at ${top.price:,.2f}" if top.price is not None else ""
    if best:
        return f"The {best} one is {name}{price}."
    if len(recs) == 1:
        return f"My pick is {name}{price}."
    return f"My top pick is {name}{price}. I found {len(recs) - 1} other option{'s' if len(recs) > 2 else ''} too."


def superlative_pick(r: RouterOutput, recs: list[Recommendation], ev: Evidence) -> tuple[Recommendation, str] | None:
    """For "which one is cheapest / best rated?" about shown products: the card of the right answer, compared over
    every product asked about (price as a card would show it, live when matched), and its label."""
    if r.relation_to_previous != "about_shown_products" or not recs:
        return None
    n = next((x for x in r.needs if x.relation in ("lower_is_better", "higher_is_better") and x.dimension in ("price", "rating")), None)
    if n is None:
        return None
    label = {("price", "lower_is_better"): "cheapest", ("price", "higher_is_better"): "most expensive",
             ("rating", "higher_is_better"): "best-rated", ("rating", "lower_is_better"): "lowest-rated"}[(n.dimension, n.relation)]
    cards = {x.doc_id: x for x in recs}
    for p in ev.products:
        if p.doc_id not in cards and (p.found_for == "referenced" or p.doc_id in r.referenced_products):
            cards.update({c.doc_id: c for c in build_recommendations(AnswerOutput(outcome="answer_question", picks=[AnswerPick(product=p.doc_id)]), ev, bool(ev.live))})
    values = {d: (c.price if n.dimension == "price" else c.rating) for d, c in cards.items()}
    known = {d: v for d, v in values.items() if v is not None}
    if not known:
        return None
    best = (min if n.relation == "lower_is_better" else max)(known.values())
    if values.get(recs[0].doc_id) == best:
        return recs[0], label            # the answer's own top pick is (one of) the winners
    winner = next(d for d, v in known.items() if v == best)
    return cards[winner].model_copy(update={"rank": 1, "why": ""}), label


def verify(r: RouterOutput, ev: Evidence, recs: list[Recommendation], notes: list[str]) -> tuple[list[Recommendation], dict[str, list[str]], str | None, bool]:
    """The critic part, in code: (kept cards, removed {doc_id: need ids}, superlative label, text must be replaced).
    Must needs are checked again with the price the card shows; for questions about shown products they become
    caveats instead. "Which one is cheapest?" has one answer, the real one."""
    hits = {p.doc_id: p.hit for p in ev.products}
    removed: dict[str, list[str]] = {}
    if not (r.relation_to_previous == "about_shown_products" and r.task in ("product_question", "compare_products")):
        for rec in recs:
            bad = [i for i, st in check_must_needs(hits[rec.doc_id], r.needs, price=rec.price).items() if st in ("not_met", "unknown")]
            if bad:
                removed[rec.doc_id] = bad
                notes.append(f"{rec.doc_id} removed: must need(s) {', '.join(bad)} not met with the price shown")
    kept = [x.model_copy(update={"rank": i}) for i, x in enumerate((x for x in recs if x.doc_id not in removed), 1)]
    replace = bool(removed) and bool(kept)
    label = None
    best = superlative_pick(r, kept, ev)
    if best:
        card, label = best
        if card.doc_id != kept[0].doc_id:
            notes.append(f"top pick {kept[0].doc_id} replaced by the real {label} {card.doc_id}")
            replace = True
        kept = [card]
    return kept, removed, label, replace


def answerer_node(state: dict) -> dict:
    t0 = time.perf_counter()
    r = RouterOutput.model_validate(state["router"])
    s = Strategy.model_validate(state.get("strategy") or {"catalog_search": False})
    ev = Evidence.model_validate(state.get("evidence") or {})
    wants_live = any(a.info in LIVE_ASKS for a in r.asks_for)
    ids: list[str] = []
    notes: list[str] = []
    degraded = None
    if not ev.products and any(n.reason == "tool_failed" for n in ev.not_found):
        a, source = _no_evidence_answer(ev, r), "no evidence"   # an outage: the fixed "please try again"
    elif not ev.products:
        try:   # nothing to show: the answerer explains, from the structured reasons, in its own words
            prompt, ids = system_prompt("answerer")
            raw = provider.structured(AnswerOutput, prompt, _user_message(state, r, s, ev), "default", node="answerer", prompt_id=ids[-1])
            a, source = AnswerOutput.model_validate(raw.model_dump()).model_copy(update={"outcome": "none_fit", "picks": []}), "llm"
        except Exception as e:  # noqa: BLE001 - the fixed sentence
            log.warning("answerer LLM failed on an empty result: %s", e)
            a, source, degraded = _no_evidence_answer(ev, r), "no evidence", e.__class__.__name__
        if not a.lead:
            a, source = _no_evidence_answer(ev, r), "no evidence"
    else:
        try:
            prompt, ids = system_prompt("answerer")
            raw = provider.structured(AnswerOutput, prompt, _user_message(state, r, s, ev), "default",
                                      node="answerer", prompt_id=ids[-1])
            a, source = AnswerOutput.model_validate(raw.model_dump()), "llm"
        except Exception as e:  # noqa: BLE001 - any LLM failure degrades to evidence cards with a plain sentence
            log.warning("answerer LLM failed, evidence cards: %s", e)
            a, source, degraded = fallback_answer(ev, r), "fallback", e.__class__.__name__
    a = a.model_copy(update={"spoken": truncate_words(a.spoken or a.lead)})
    recs = build_recommendations(a, ev, wants_live) if a.outcome != "none_fit" else []
    recs, removed, label, replace = verify(r, ev, recs, notes) if recs else ([], {}, None, False)
    if a.outcome != "none_fit" and not recs:
        needs = {n.id: n for n in r.needs}
        if removed:
            lead = replies.none_confirmed([needs[i] for i in dict.fromkeys(i for v in removed.values() for i in v) if i in needs])
            a = AnswerOutput(outcome="none_fit", lead=lead, spoken=lead)
        else:
            a = _no_evidence_answer(ev, r)
        source = "code" if source == "llm" else source
    elif replace:
        lead = plain_lead(recs, label)
        a = a.model_copy(update={"picks": [AnswerPick(product=x.doc_id, why=x.why) for x in recs], "lead": lead, "spoken": lead, "follow_up": None})
        source = "code"
    numbers_bad: list[str] = []
    if source == "llm":
        before = a.lead
        a, recs, numbers_bad = check_numbers(a, recs, ev, r, notes)
        if a.lead != before:
            source = "code"          # the lead is now the plain sentence
    known = {p.doc_id for p in ev.products}
    data = {"source": source, "outcome": a.outcome, "picks": [p.product for p in a.picks], "removed": removed, "notes": notes,
            "dropped_picks": [p.product for p in a.picks if p.product not in known]}
    if replace:
        data["neutral"] = True
    if degraded:
        data["degraded"] = degraded
    report = CriticReport(verdict="pass", grounded=not removed and not numbers_bad, unsupported_claims=numbers_bad,
                          constraint_violations=[f"{d} fails {', '.join(v)}" for d, v in removed.items()],
                          notes="code checks only (picks in evidence, must needs, superlative, numbers in the text); no LLM critic")
    return {"answer": a.model_dump(mode="json"), "recommendations": [x.model_dump(mode="json") for x in recs],
            "lead_source": "llm" if source == "llm" else "code", "critic": {"report": report.model_dump(mode="json")},
            "prompts_used": add_prompts(state, ids),
            "trace": trace(state, "answerer", t0, f"{a.outcome}; {len(recs)} recommendation(s) [{source}]"
                           + ("; picks changed by the checks: plain sentence" if replace else ""), **data)}
