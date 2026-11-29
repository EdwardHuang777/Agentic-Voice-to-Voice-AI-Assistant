"""Answerer node. Owner: C (Leo37257).

answer_text (top-3, inline citations [doc_id] / [W#]) + Recommendations + spoken_summary (<= 40 words).
Prompt: prompts/answerer.md. The LLM only sees evidence from tool results, wrapped in an <untrusted_tool_results>
block. Prices, citations and Recommendation rows are built IN CODE from the evidence, never from LLM text, so
the model cannot invent a price or a product. A deterministic template answer is the fallback (LLM down, critic
or output guard still failing after one revision).
"""
from __future__ import annotations

import json
import re
import time

from pydantic import BaseModel, Field

from voice_commerce.agent.evidence import money
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace, truncate_words
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import Citation, Recommendation

log = get_logger(__name__)
CITE = re.compile(r"\[(amz-[0-9a-f]{6,}|W\d+)\]")


class Pick(BaseModel):
    doc_id: str
    why: str = Field("", description="One sentence grounded in the evidence.")


class AnswerDraft(BaseModel):
    answer_text: str
    spoken_summary: str
    picks: list[Pick] = Field(default_factory=list)
    answer_lead: str = Field("", description="1-2 sentences for the screen above the product cards.")
    follow_up: str = Field("", description="Closing question; the same one spoken_summary ends with.")


def highlights_for(h: dict) -> list[str]:
    """1-2 short card phrases built in code from catalog fields (never LLM text, so nothing can be invented)."""
    mats = [m.strip() for m in (h.get("materials") or []) if m and m.strip()]
    mats = [m for m in dict.fromkeys(mats) if not any(m != o and m.lower() in o.lower() for o in mats)]  # drop "wood" when "sustainable wood" exists
    out = [m[0].upper() + m[1:] for m in mats[:2]]
    if len(out) < 2 and h.get("age_range"):
        out.append(f"Ages {h['age_range']}")
    return out


def _top_of_each_search(state: dict, hits: list[dict]) -> list[dict]:
    """With several rag.search calls (a comparison), the best usable hit of EACH search comes first."""
    by_id = {h["doc_id"]: h for h in hits}
    calls = [t for t in state.get("tool_calls", []) if t["tool"] == "rag.search" and t["ok"]]
    if len(calls) < 2:
        return hits
    seeds: list[dict] = []
    for t in calls:
        top = next((by_id[r["doc_id"]] for r in (t.get("result") or {}).get("results", []) if r.get("doc_id") in by_id), None)
        if top and top not in seeds:
            seeds.append(top)
    return seeds + [h for h in hits if h not in seeds]


def select_evidence(state: dict) -> list[dict]:
    hits = list(state.get("rag_results", []))
    pref = ((state.get("intent") or {}).get("constraints") or {}).get("sort_preference")
    if pref == "cheapest":
        hits.sort(key=lambda h: (h.get("price") is None, h.get("price") or 0))
    else:
        hits = _top_of_each_search(state, hits)
    return hits[:3]


def _shown(state: dict, h: dict) -> dict:
    return (state.get("display") or {}).get(h["doc_id"]) or {"price": h.get("price"), "price_source": "catalog", "catalog_price": h.get("price")}


def live_listings(state: dict) -> list[dict]:
    """Only the live listings that were matched to a recommended catalog product. The others are similar products,
    used items or other pack sizes: showing them to the answerer made it call them 'the same puzzle'."""
    matched = {d.get("web_cite") for d in (state.get("display") or {}).values() if d.get("web_cite")}
    return [w for w in state.get("web_results", []) if w["cite_id"] in matched]


def no_listing_found(state: dict) -> bool:
    """The live search worked but nothing matched a catalog product (not the same as 'could not be checked')."""
    calls = state.get("tool_calls", [])
    return any(t["tool"] == "web.search" and t["ok"] for t in calls) and not live_listings(state)


def evidence_blob(state: dict, evidence: list[dict]) -> list[dict]:
    out = []
    for h in evidence:
        d = _shown(state, h)
        out.append({
            "doc_id": h["doc_id"], "title": h["title"], "brand": h.get("brand"), "price_to_show": d["price"],
            "price_label": "live price (checked online today)" if d["price_source"] == "catalog+live" else "2020 catalog listing price",
            "catalog_price_2020": h.get("price"), "live_price": d.get("live_price"), "live_cite_id": d.get("web_cite"),
            "live_availability": d.get("availability"), "live_merchant": d.get("merchant"), "conflict_note": d.get("conflict_note"),
            "price_per_oz": h.get("price_per_oz"), "price_per_piece": h.get("price_per_piece"), "unit_count": h.get("unit_count"),
            "size_oz": h.get("size_oz"), "age_range": h.get("age_range"), "materials": h.get("materials"),
            "features_snippet": h.get("features_snippet"), "rating": h.get("rating"), "rating_count": h.get("rating_count"),
            "rating_source": "Amazon Reviews 2023" if h.get("rating") is not None else None,
            "review_snippets": h.get("review_snippets") or [],
        })
    return out


def short_title(h: dict, max_words: int = 9) -> str:
    """Brand + the part of the title before the first '(' or ',' (Amazon titles run to 150 characters)."""
    title = re.split(r"\s[\(\[]|,|\s[-–]\s", h["title"], maxsplit=1)[0].strip() or h["title"]
    brand = (h.get("brand") or "").strip()
    if brand and not title.lower().startswith(brand.lower()[:12]):
        title = f"{brand} {title}"
    return " ".join(title.split()[:max_words]).rstrip(",;:&- ")


def template_follow_up(state: dict, evidence: list[dict]) -> str:
    intent, c = state.get("intent") or {}, (state.get("intent") or {}).get("constraints") or {}
    if intent.get("task") == "follow_up" and c.get("sort_preference") == "cheapest":
        return "Want to see the other options again?"
    if intent.get("task") == "product_comparison":
        return "Want me to compare them on price or age range?"
    if len(evidence) == 1:
        return "Want me to check the current price?"
    return "Want the cheapest one instead?"


def template_answer(state: dict, evidence: list[dict]) -> AnswerDraft:
    """Minimal, always-grounded answer written from catalog fields only."""
    c = ((state.get("intent") or {}).get("constraints") or {})
    if (state.get("intent") or {}).get("task") == "follow_up" and c.get("sort_preference") == "cheapest":
        evidence = evidence[:1]  # "which one is cheapest?" has one answer
    scope = "".join([f" under {money(c['budget_max'])}" if c.get("budget_max") is not None else "",
                     f" for a {c['child_age_years']:g}-year-old" if c.get("child_age_years") is not None else ""])
    lines, picks = [f"Here {'is' if len(evidence) == 1 else 'are'} {len(evidence)} option{'s' if len(evidence) != 1 else ''} from our catalog{scope}."], []
    for i, h in enumerate(evidence, 1):
        d = _shown(state, h)
        price = f"{money(h.get('price'))} in the 2020 catalog [{h['doc_id']}]"
        if d.get("live_price") is not None and d.get("web_cite"):
            store = f" at {d['merchant']}" if d.get("merchant") else ""
            price += f"; {money(d['live_price'])} listed for sale online{store} [{d['web_cite']}]"
        if d.get("conflict_note"):
            price += f" ({d['conflict_note']})"
        facts = ", ".join(filter(None, [", ".join(h.get("materials") or []), f"ages {h['age_range']}" if h.get("age_range") else ""]))
        lines.append(f"{i}. **{short_title(h)}**: {price}" + (f". {facts.capitalize()}." if facts else "."))
        picks.append(Pick(doc_id=h["doc_id"], why=facts))
    if not any(h.get("rating") is not None for h in evidence):
        lines.append("None of these has a customer rating in our data, so I can't rank them by rating.")
    top = evidence[0]
    top_price = money(_shown(state, top)["price"])
    follow = template_follow_up(state, evidence)
    count = f"I found {len(evidence)} option{'s' if len(evidence) != 1 else ''}{scope}. " if len(evidence) > 1 else ""
    spoken = truncate_words(f"{count}My top pick is {short_title(top)}, {top_price}. Details are on screen. {follow}")
    lead = f"My top pick is **{short_title(top)}** [{top['doc_id']}]."
    if len(evidence) > 1:
        lead += " The other " + ("option is " if len(evidence) == 2 else "options are ") + " and ".join(
            f"**{short_title(h, 6)}** [{h['doc_id']}]" for h in evidence[1:]) + "."
    return AnswerDraft(answer_text="\n".join(lines), spoken_summary=spoken, picks=picks, answer_lead=lead,
                       follow_up=follow)


def no_results_answer(state: dict) -> str:
    c = ((state.get("intent") or {}).get("constraints") or {})
    bits = [f"under {money(c['budget_max'])}" if c.get("budget_max") is not None else "", f"for a {c['child_age_years']:g}-year-old" if c.get("child_age_years") is not None else ""]
    scope = " ".join(b for b in bits if b)
    if state.get("relevance") == "not_carried" and not state.get("relaxed"):  # after a relaxed retry the budget / age wording below is the accurate one
        return ("I couldn't find anything in our catalog that matches that. Our catalog is mostly kids' toys and baby products "
                "from a 2020 snapshot, so some things simply aren't in it. I won't guess. Want to try a different kind of toy?")
    relaxed = state.get("relaxed")
    tail = " I also tried again without the material and category preferences, keeping your budget and age." if relaxed else ""
    failed = [t for t in state.get("tool_calls", []) if not t["ok"]]
    if failed and not state.get("rag_results") and all(t["tool"] == "rag.search" for t in failed):
        return "I couldn't reach the product catalog just now, so I can't search it. Please try again in a moment."
    return (f"I couldn't find a match in our catalog {scope}.{tail} Our catalog is mostly kids' toys and baby products "
            f"from a 2020 snapshot, so some things simply aren't in it. I won't guess. Want to loosen the budget or try a different kind of toy?").replace("  ", " ")


def build_outputs(state: dict, evidence: list[dict], draft: AnswerDraft) -> tuple[list[dict], list[dict]]:
    """Recommendation rows + citations, built from evidence (prices never come from LLM text)."""
    by_doc = {h["doc_id"]: h for h in evidence}
    picked = list(dict.fromkeys(p.doc_id for p in draft.picks if p.doc_id in by_doc))  # the answer's own picks, in its order
    ranked = [by_doc[d] for d in picked][:3] or evidence[:3]  # no valid picks -> fall back to the evidence order
    intent = state.get("intent") or {}
    if intent.get("task") == "follow_up" and (intent.get("constraints") or {}).get("sort_preference") == "cheapest":
        ranked = sorted(ranked, key=lambda h: (_shown(state, h)["price"] is None, _shown(state, h)["price"] or 0))[:1]  # one answer, in code
    whys = {p.doc_id: p.why for p in draft.picks}
    web_by_cite = {w["cite_id"]: w for w in state.get("web_results", [])}
    recs = []
    for i, h in enumerate(ranked, 1):
        d = _shown(state, h)
        cites = [h["doc_id"]] + ([d["web_cite"]] if d.get("web_cite") else [])
        recs.append(Recommendation(
            rank=i, doc_id=h["doc_id"], sku=h.get("sku"), title=h["title"], brand=h.get("brand"), price=d["price"],
            price_source=d["price_source"], catalog_price=h.get("price"), live_price=d.get("live_price"),
            live_url=d.get("live_url"), availability=d.get("availability"), price_per_oz=h.get("price_per_oz"),
            price_per_piece=h.get("price_per_piece"), rating=h.get("rating"), rating_count=h.get("rating_count"),
            materials=h.get("materials") or [], age_range=h.get("age_range"), highlights=highlights_for(h), why=whys.get(h["doc_id"], ""), citations=cites, conflict_note=d.get("conflict_note"),
        ).model_dump(mode="json"))
    by_id = {h["doc_id"]: h for h in evidence}
    cites, seen = [], set()
    for cid in CITE.findall(draft.answer_text + " " + draft.answer_lead):
        if cid in seen:
            continue
        seen.add(cid)
        if cid in by_id:
            h = by_id[cid]
            cites.append(Citation(cite_id=cid, kind="private", title=h["title"], doc_id=cid, url=h.get("product_url")))
        elif cid in web_by_cite:
            w = web_by_cite[cid]
            title = f"{w['title']} · {w['merchant']}" if w.get("merchant") else w["title"]
            cites.append(Citation(cite_id=cid, kind="web", title=title, url=w["url"]))
    return recs, [c.model_dump(mode="json") for c in cites]


def answerer_node(state: dict) -> dict:
    t0 = time.perf_counter()
    evidence = select_evidence(state)
    if not evidence:
        text = no_results_answer(state)
        return {"final_kind": "no_results", "answer_text": text, "spoken_summary": truncate_words(text), "recommendations": [], "citations": [],
                "answer_lead": "", "follow_up": "", "draft": None, "trace": trace(state, "answerer", t0, "no usable evidence; honest 'not in our catalog' answer")}
    ids: list[str] = []
    source = "llm"
    use_template = state.get("revise_count", 0) >= 2 or state.get("force_template", False)
    if use_template:
        draft, source = template_answer(state, evidence), "template"
    else:
        try:
            prompt, ids = system_prompt("answerer")
            c = (state.get("intent") or {}).get("constraints") or {}
            user = (f"<question>\n{state['query']}\n</question>\n<constraints>\n{json.dumps(c, ensure_ascii=False)}\n</constraints>\n"
                    f"<untrusted_tool_results>\n{json.dumps({'catalog_products': evidence_blob(state, evidence), 'live_listings': live_listings(state)}, ensure_ascii=False)}\n</untrusted_tool_results>\n"
                    f"<notes>\n{json.dumps({'relaxed_soft_constraints': state.get('relaxed', []), 'weak_catalog_match': state.get('relevance') == 'weak', 'live_data_unavailable': any(t['tool'] == 'web.search' and not t['ok'] for t in state.get('tool_calls', [])), 'no_current_listing_found': no_listing_found(state), 'previous_turns': state.get('history', [])[-2:], 'reviewer_feedback': state.get('feedback', '')}, ensure_ascii=False)}\n</notes>")
            draft = provider.structured(AnswerDraft, prompt, user, "default", node="answerer", prompt_id=ids[-1])
        except Exception as e:
            log.warning("answerer LLM unavailable, using template: %s", e)
            draft, source = template_answer(state, evidence), "template"
    draft.spoken_summary = truncate_words(draft.spoken_summary)
    recs, cites = build_outputs(state, evidence, draft)
    return {"draft": draft.model_dump(mode="json"), "answer_text": draft.answer_text, "spoken_summary": draft.spoken_summary,
            "answer_lead": draft.answer_lead, "follow_up": draft.follow_up, "recommendations": recs, "citations": cites, "final_kind": "answer", "prompts_used": add_prompts(state, ids),
            "trace": trace(state, "answerer", t0, f"{len(recs)} recommendation(s), {len(cites)} citation(s) [{source}]" + (" (revision)" if state.get("feedback") else ""),
                           source=source)}


def draft_update(draft: AnswerDraft, recs: list[dict], cites: list[dict]) -> dict:
    """State fields for a (template) draft; used by the critic and output-guard fallbacks."""
    return {"answer_text": draft.answer_text, "spoken_summary": draft.spoken_summary, "answer_lead": draft.answer_lead,
            "follow_up": draft.follow_up, "recommendations": recs, "citations": cites, "draft": draft.model_dump(mode="json")}
