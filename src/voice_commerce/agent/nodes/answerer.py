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


def select_evidence(state: dict) -> list[dict]:
    hits = list(state.get("rag_results", []))
    pref = ((state.get("intent") or {}).get("constraints") or {}).get("sort_preference")
    if pref == "cheapest":
        hits.sort(key=lambda h: (h.get("price") is None, h.get("price") or 0))
    return hits[:3]


def _shown(state: dict, h: dict) -> dict:
    return (state.get("display") or {}).get(h["doc_id"]) or {"price": h.get("price"), "price_source": "catalog", "catalog_price": h.get("price")}


def evidence_blob(state: dict, evidence: list[dict]) -> list[dict]:
    out = []
    for h in evidence:
        d = _shown(state, h)
        out.append({
            "doc_id": h["doc_id"], "title": h["title"], "brand": h.get("brand"), "price_to_show": d["price"],
            "price_label": "live price (checked online today)" if d["price_source"] == "catalog+live" else "2020 catalog listing price",
            "catalog_price_2020": h.get("price"), "live_price": d.get("live_price"), "live_cite_id": d.get("web_cite"),
            "live_availability": d.get("availability"), "conflict_note": d.get("conflict_note"),
            "price_per_oz": h.get("price_per_oz"), "price_per_piece": h.get("price_per_piece"), "unit_count": h.get("unit_count"),
            "size_oz": h.get("size_oz"), "age_range": h.get("age_range"), "materials": h.get("materials"),
            "features_snippet": h.get("features_snippet"), "rating": h.get("rating"),
        })
    return out


def template_answer(state: dict, evidence: list[dict]) -> AnswerDraft:
    """Minimal, always-grounded answer written from catalog fields only."""
    c = ((state.get("intent") or {}).get("constraints") or {})
    scope = "".join([f" under {money(c['budget_max'])}" if c.get("budget_max") is not None else "",
                     f" for a {c['child_age_years']:g}-year-old" if c.get("child_age_years") is not None else ""])
    lines, picks = [f"Here {'is' if len(evidence) == 1 else 'are'} {len(evidence)} option{'s' if len(evidence) != 1 else ''} from our catalog{scope}."], []
    for i, h in enumerate(evidence, 1):
        d = _shown(state, h)
        price = f"{money(h.get('price'))} in the 2020 catalog [{h['doc_id']}]"
        if d.get("live_price") is not None and d.get("web_cite"):
            price += f"; {money(d['live_price'])} online now [{d['web_cite']}]"
        if d.get("conflict_note"):
            price += f" ({d['conflict_note']})"
        facts = ", ".join(filter(None, [", ".join(h.get("materials") or []), f"ages {h['age_range']}" if h.get("age_range") else ""]))
        lines.append(f"{i}. **{h['title']}**: {price}" + (f". {facts.capitalize()}." if facts else "."))
        picks.append(Pick(doc_id=h["doc_id"], why=facts))
    lines.append("The catalog has no customer ratings, so I can't rank these by rating.")
    top = evidence[0]
    top_price = money(_shown(state, top)["price"])
    short = " ".join(top["title"].split()[:7]).rstrip(",;:&- ")
    spoken = truncate_words(f"I found {len(evidence)} option{'s' if len(evidence) != 1 else ''}. My top pick is {short}, {top_price}. Details are on screen. Want the cheapest instead?")
    return AnswerDraft(answer_text="\n".join(lines), spoken_summary=spoken, picks=picks)


def no_results_answer(state: dict) -> str:
    c = ((state.get("intent") or {}).get("constraints") or {})
    bits = [f"under {money(c['budget_max'])}" if c.get("budget_max") is not None else "", f"for a {c['child_age_years']:g}-year-old" if c.get("child_age_years") is not None else ""]
    scope = " ".join(b for b in bits if b)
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
            price_per_piece=h.get("price_per_piece"), rating=h.get("rating"), materials=h.get("materials") or [],
            age_range=h.get("age_range"), why=whys.get(h["doc_id"], ""), citations=cites, conflict_note=d.get("conflict_note"),
        ).model_dump(mode="json"))
    by_id = {h["doc_id"]: h for h in evidence}
    cites, seen = [], set()
    for cid in CITE.findall(draft.answer_text):
        if cid in seen:
            continue
        seen.add(cid)
        if cid in by_id:
            h = by_id[cid]
            cites.append(Citation(cite_id=cid, kind="private", title=h["title"], doc_id=cid, url=h.get("product_url")))
        elif cid in web_by_cite:
            w = web_by_cite[cid]
            cites.append(Citation(cite_id=cid, kind="web", title=w["title"], url=w["url"]))
    return recs, [c.model_dump(mode="json") for c in cites]


def answerer_node(state: dict) -> dict:
    t0 = time.perf_counter()
    evidence = select_evidence(state)
    if not evidence:
        text = no_results_answer(state)
        return {"final_kind": "no_results", "answer_text": text, "spoken_summary": truncate_words(text), "recommendations": [], "citations": [],
                "draft": None, "trace": trace(state, "answerer", t0, "no usable evidence; honest 'not in our catalog' answer")}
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
                    f"<untrusted_tool_results>\n{json.dumps({'catalog_products': evidence_blob(state, evidence), 'live_listings': state.get('web_results', [])}, ensure_ascii=False)}\n</untrusted_tool_results>\n"
                    f"<notes>\n{json.dumps({'relaxed_soft_constraints': state.get('relaxed', []), 'live_data_unavailable': any(t['tool'] == 'web.search' and not t['ok'] for t in state.get('tool_calls', [])), 'previous_turns': state.get('history', [])[-2:], 'reviewer_feedback': state.get('feedback', '')}, ensure_ascii=False)}\n</notes>")
            draft = provider.structured(AnswerDraft, prompt, user, "default", node="answerer", prompt_id=ids[-1])
        except Exception as e:
            log.warning("answerer LLM unavailable, using template: %s", e)
            draft, source = template_answer(state, evidence), "template"
    draft.spoken_summary = truncate_words(draft.spoken_summary)
    recs, cites = build_outputs(state, evidence, draft)
    return {"draft": draft.model_dump(mode="json"), "answer_text": draft.answer_text, "spoken_summary": draft.spoken_summary,
            "recommendations": recs, "citations": cites, "final_kind": "answer", "prompts_used": add_prompts(state, ids),
            "trace": trace(state, "answerer", t0, f"{len(recs)} recommendation(s), {len(cites)} citation(s) [{source}]" + (" (revision)" if state.get("feedback") else ""),
                           source=source)}
