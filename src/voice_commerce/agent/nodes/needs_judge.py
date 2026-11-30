"""Needs judge (inside the retriever). Owner: C (Leo37257).

Runs before the answerer, so the answer can only use products that meet the shopper's must needs. Code checks the
structured needs (`checks.check_must_needs`); one LLM call (prompts/needs_judge.md) judges what code cannot: "other"
must needs ("no batteries"), product types the category and title do not show, and hazards (magnets, button
batteries, cords). It sees only the needs and the evidence. A failed call: every such need is unknown (the product
is removed), no hazards.
"""
from __future__ import annotations

import json

from voice_commerce.agent.nodes._common import system_prompt
from voice_commerce.agent.nodes.checks import check_must_needs, judge_needed
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import EvidenceProduct, Need, NeedsJudge

log = get_logger(__name__)


def _call(needs: list[Need], products: list[EvidenceProduct]) -> tuple[NeedsJudge, list[str]]:
    prompt, ids = system_prompt("needs_judge")
    want = [{"id": n.id, "dimension": n.dimension, "label": n.label, "relation": n.relation, "value": n.value or n.quote} for n in needs]
    items = [{"doc_id": p.doc_id, "title": p.hit.title, "brand": p.hit.brand, "category": p.hit.category,
              "materials": p.hit.materials, "age_range": p.hit.age_range, "features": p.hit.features_snippet,
              "reviews": p.hit.review_snippets[:2]} for p in products]
    user = (f"<needs>\n{json.dumps(want, ensure_ascii=False)}\n</needs>\n"
            f"<untrusted_tool_results>\n{json.dumps(items, ensure_ascii=False)}\n</untrusted_tool_results>")
    out = provider.structured(NeedsJudge, prompt, user, "fast", node="needs_judge", prompt_id=ids[-1])
    return NeedsJudge.model_validate(out.model_dump()), ids


def judge_products(products: list[EvidenceProduct], needs: list[Need], notes: list[str]) -> tuple[list[EvidenceProduct], list[str]]:
    """Each product with `unmet` (must need ids not met or not confirmed) and `hazards` filled. Returns the products
    and the prompt ids used. Code decides the structured needs; the LLM the rest (only when there are products)."""
    if not products:
        return [], []
    code = {p.doc_id: check_must_needs(p.hit, needs) for p in products}
    by_id = {n.id: n for n in needs}
    llm_needs = {n.id for n in judge_needed(needs)} | {i for st in code.values() for i, s in st.items() if s == "defer"}
    ids: list[str] = []
    verdicts: dict[str, dict[str, str]] = {}
    hazards: dict[str, list[str]] = {}
    if not llm_needs and all(p.found_for == "referenced" for p in products):
        return [p.model_copy(update={"unmet": [i for i, st in code[p.doc_id].items() if st != "met"],
                                     "unconfirmed": [i for i, st in code[p.doc_id].items() if st == "unknown"]}) for p in products], []
    try:
        out, ids = _call([by_id[i] for i in sorted(llm_needs)], products)
        known = {p.doc_id for p in products}
        for j in out.judgements:
            if j.product not in known:
                notes.append(f"needs judge: unknown product {j.product} dropped")
                continue
            verdicts[j.product] = {s.need: s.status for s in j.needs if s.need in llm_needs}
            hazards[j.product] = list(dict.fromkeys(j.hazards))
    except Exception as e:  # noqa: BLE001 - a failed judge: what only it can decide stays unknown (strict)
        log.warning("needs judge failed: %s", e)
        notes.append(f"needs judge failed ({e.__class__.__name__}): its needs count as unknown")
    out_products = []
    for p in products:
        statuses = {i: s for i, s in code[p.doc_id].items() if s != "defer"}
        for i in llm_needs:
            if i in code[p.doc_id] and code[p.doc_id][i] != "defer":
                continue                                   # code already settled it for this product
            statuses[i] = verdicts.get(p.doc_id, {}).get(i, "unknown")
        unmet = [i for i, s in statuses.items() if s != "met"]
        unknown = [i for i, s in statuses.items() if s == "unknown"]
        out_products.append(p.model_copy(update={"unmet": unmet, "unconfirmed": unknown, "hazards": hazards.get(p.doc_id, [])}))
    return out_products, ids
