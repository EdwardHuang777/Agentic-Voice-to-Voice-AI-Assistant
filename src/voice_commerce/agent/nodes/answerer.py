"""Answerer node: which products to recommend, and the words the shopper reads and hears. Owner: C (Leo37257).

One structured LLM call (prompts/answerer.md) -> AnswerOutput: the outcome (recommend / none fit / answer a
question), up to three picks chosen from the evidence (an enum of the evidence doc ids), the lead sentence for the
screen, the spoken summary and an optional follow-up question. The text is free and natural; nothing in it is
parsed. Everything with a number or an id is built in code from the evidence: the cards (`Recommendation`), the
citations, the `answer_text` line per product, and the caveats.

No evidence -> a fixed "not in our catalog" answer without an LLM call. A failed LLM call -> `fallback_answer`:
the evidence products in order with a neutral sentence (the critic's must-need checks still apply).
"""
from __future__ import annotations

import json
import re
import time
from typing import Literal

from pydantic import Field, create_model

from voice_commerce.agent import replies
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace, truncate_words
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
    Citation,
    Evidence,
    NeedCheck,
    Recommendation,
    RouterOutput,
    Strategy,
)

log = get_logger(__name__)
MAX_PICKS = 3
LIVE_ASKS = ("current_price", "availability", "other_stores_price")
EVIDENCE_FIELDS = ("doc_id", "title", "brand", "category", "price", "price_per_piece", "price_per_oz", "unit_count", "rating",
                   "rating_count", "review_snippets", "materials", "age_range", "features_snippet")


def answer_schema(product_ids: list[str]) -> type[AnswerOutput]:
    """AnswerOutput whose picks can only name products in the evidence."""
    if not product_ids:
        return AnswerOutput
    pick = create_model("AnswerPickForTurn", __base__=AnswerPick, product=(Literal.__getitem__(tuple(product_ids)), ...))
    return create_model("AnswerOutputForTurn", __base__=AnswerOutput, picks=(list[pick], Field(default_factory=list)))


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
    return next((w for w in ev.live if w.product == doc_id and w.match in ("sku", "same_product")), None)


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


def build_caveats(ev: Evidence, recs: list[Recommendation], needs_check: list[NeedCheck], r: RouterOutput) -> list[str]:
    """Short notes from what the agent knows (never LLM text)."""
    out: list[str] = []
    stores = {w.cite_id: w.store for w in ev.live}
    for rec in recs:
        if rec.price_source == "catalog+live" and rec.catalog_price is not None and rec.live_price != rec.catalog_price:
            store = next((stores.get(c) for c in rec.citations[1:]), None)
            out.append(f"Live price ${rec.live_price:,.2f}{f' at {store}' if store else ''}; the January 2020 catalog price was ${rec.catalog_price:,.2f}.")
    needs = {n.id: n for n in r.needs}
    relaxed = [needs[i].quote for i in ev.relaxed if i in needs]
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
    if recs:
        for n in r.needs:
            if n.strength != "preference" or n.dimension not in ("other", "material"):
                continue
            states = [c.status for c in needs_check if c.need == n.id and c.product in shown]
            if states and all(s == "unknown" for s in states):
                out.append(f"The listings don't say whether they are {n.value or n.label}.")
    return list(dict.fromkeys(out))


def fallback_answer(ev: Evidence, r: RouterOutput) -> AnswerOutput:
    """No LLM: the evidence products in evidence order with a neutral sentence."""
    picks = [AnswerPick(product=p.doc_id) for p in ev.products[:MAX_PICKS]]
    lead = replies.neutral_lead(len(picks), r.needs)
    return AnswerOutput(outcome="recommend" if picks else "none_fit", picks=picks, lead=lead, spoken=lead)


def _no_evidence_answer(ev: Evidence, r: RouterOutput) -> AnswerOutput:
    carried = not any(n.reason == "low_relevance" for n in ev.not_found)
    lead = replies.no_match(r.needs) if carried else replies.NOT_CARRIED
    return AnswerOutput(outcome="none_fit", lead=lead, spoken=lead)


def _user_message(state: dict, r: RouterOutput, s: Strategy, ev: Evidence) -> str:
    products = [{k: v for k, v in p.hit.model_dump(mode="json").items() if k in EVIDENCE_FIELDS} for p in ev.products]
    live = [w.model_dump(mode="json", include={"cite_id", "product", "price", "store", "availability"})
            for w in ev.live if w.match in ("sku", "same_product")]
    request = {"task": r.task, "relation_to_previous": r.relation_to_previous,
               "needs": [n.model_dump(mode="json", exclude={"id"}) | {"id": n.id} for n in r.needs],
               "asks_for": [a.info for a in r.asks_for], "named_products": [p.model_dump(mode="json") for p in r.named_products],
               "criteria": list(s.criteria)}
    notes = {"not_found": [n.model_dump(mode="json") for n in ev.not_found], "relaxed_needs": list(ev.relaxed)}
    parts = [f"<question>\n{state.get('masked', '')}\n</question>",
             f"<request>\n{json.dumps(request, ensure_ascii=False)}\n</request>",
             f"<untrusted_tool_results>\n{json.dumps({'catalog_products': products, 'live_listings': live}, ensure_ascii=False)}\n</untrusted_tool_results>",
             f"<notes>\n{json.dumps(notes, ensure_ascii=False)}\n</notes>",
             f"<previous_turns>\n{json.dumps((state.get('history') or [])[-2:], ensure_ascii=False)}\n</previous_turns>"]
    if state.get("feedback"):
        parts.append(f"<revision_requests>\n{json.dumps(state['feedback'], ensure_ascii=False)}\n</revision_requests>")
    return "\n".join(parts)


def answerer_node(state: dict) -> dict:
    t0 = time.perf_counter()
    r = RouterOutput.model_validate(state["router"])
    s = Strategy.model_validate(state.get("strategy") or {"catalog_search": False})
    ev = Evidence.model_validate(state.get("evidence") or {})
    excluded = {f.get("product") for f in state.get("feedback") or [] if f.get("type") == "must_need_not_met"}
    if excluded:   # the critic removed these picks: a revision cannot choose them again
        ev = ev.model_copy(update={"products": [p for p in ev.products if p.doc_id not in excluded]})
    wants_live = any(a.info in LIVE_ASKS for a in r.asks_for)
    ids: list[str] = []
    degraded = None
    if not ev.products:
        a, source = _no_evidence_answer(ev, r), "no evidence"
    else:
        try:
            prompt, ids = system_prompt("answerer")
            raw = provider.structured(answer_schema([p.doc_id for p in ev.products]), prompt, _user_message(state, r, s, ev), "default",
                                      node="answerer", prompt_id=ids[-1])
            a, source = AnswerOutput.model_validate(raw.model_dump()), "llm"
        except Exception as e:  # noqa: BLE001 - any LLM failure degrades to evidence cards with a neutral sentence
            log.warning("answerer LLM failed, evidence cards: %s", e)
            a, source, degraded = fallback_answer(ev, r), "fallback", e.__class__.__name__
    a = a.model_copy(update={"spoken": truncate_words(a.spoken or a.lead)})
    recs = build_recommendations(a, ev, wants_live) if a.outcome != "none_fit" else []
    if a.outcome != "none_fit" and not recs:
        a = _no_evidence_answer(ev, r)
    data = {"source": source, "outcome": a.outcome, "picks": [p.product for p in a.picks]}
    if degraded:
        data["degraded"] = degraded
    return {"answer": a.model_dump(mode="json"), "recommendations": [x.model_dump(mode="json") for x in recs],
            "lead_source": "llm" if source == "llm" else "code",
            "prompts_used": add_prompts(state, ids),
            "trace": trace(state, "answerer", t0, f"{a.outcome}; {len(recs)} recommendation(s) [{source}]"
                           + (" (revision)" if state.get("feedback") else ""), **data)}

