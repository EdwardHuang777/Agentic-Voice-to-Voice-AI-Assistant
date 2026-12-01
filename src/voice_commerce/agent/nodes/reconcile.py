"""Reconciliation: which live listing belongs to which catalog product. Owner: C (Leo37257).

INSTRUCTION.md: "Reconcile product matches using SKU, brand, title, or similarity." An ASIN found in a listing's URL
(or written as an ASIN token) is a certain match and is decided in code; everything else is judged by an LLM
(prompts/reconcile.md).
"""
from __future__ import annotations

import json
import re

from voice_commerce.agent.nodes._common import system_prompt
from voice_commerce.config import settings
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import (
    Evidence,
    EvidenceProduct,
    ListingMatch,
    LiveListing,
    NotFound,
    ReconcileOutput,
    Reconciliation,
    WebResult,
)

log = get_logger(__name__)

_ASIN_IN_PATH = re.compile(r"/(?:dp|gp/product|product)/([A-Z0-9]{10})(?:[/?#]|$)", re.IGNORECASE)
_ASIN_TOKEN = re.compile(r"(?<![A-Za-z0-9])(B0[A-Z0-9]{8})(?![A-Za-z0-9])")


def extract_asins(web: WebResult) -> set[str]:
    """ASIN identifiers in the listing's URL path, URL, title or snippet (an identifier format, like a SKU)."""
    found = {m.upper() for m in _ASIN_IN_PATH.findall(web.url or "")}
    for text in (web.url or "", web.title or "", web.snippet or ""):
        found.update(m.upper() for m in _ASIN_TOKEN.findall(text))
    return found


# ── matching ──────────────────────────────────────────────────────────────────────────────────────────────


def _web(listing: dict) -> WebResult:
    return WebResult.model_validate({k: v for k, v in listing.items() if k in WebResult.model_fields})


def judge_listings(products: list[EvidenceProduct], listings: list[dict]) -> tuple[dict[str, ListingMatch], list[str]]:
    """One LLM call: for each listing, same product / different product / unsure. Raises on failure."""
    prompt, ids = system_prompt("reconcile")
    catalog = [{"doc_id": p.doc_id, "title": p.hit.title, "brand": p.hit.brand, "sku": p.hit.sku, "price_2020": p.hit.price,
                "unit_count": p.hit.unit_count, "size_oz": p.hit.size_oz, "features": p.hit.features_snippet} for p in products]
    live = [{"listing": w["cite_id"], "checked_for": w.get("for_product"), "title": w.get("title"), "snippet": w.get("snippet"),
             "price": w.get("price"), "store": w.get("merchant")} for w in listings]
    user = (f"<catalog_products>\n{json.dumps(catalog, ensure_ascii=False)}\n</catalog_products>\n"
            f"<untrusted_tool_results>\n{json.dumps(live, ensure_ascii=False)}\n</untrusted_tool_results>")
    out = provider.structured(ReconcileOutput, prompt, user, "fast",
                              node="reconciler", prompt_id=ids[-1])
    wanted = {w["cite_id"] for w in listings}
    return {m.listing: m for m in out.matches if m.listing in wanted}, ids   # unknown listing ids dropped


def reconcile_listings(products: list[EvidenceProduct], listings: list[dict], blocked: set[str],
                       notes: list[str] | None = None) -> tuple[list[LiveListing], list[NotFound]]:
    """Live listings with their match, and the price checks that found no usable listing.
    `listings`: WebResult dumps plus `cite_id` and `for_product` (the doc_id the search was for). Blocked listings
    are never judged. SKU matches are decided in code; the rest by one LLM call (prompts/reconcile.md). Only
    `sku` / `same_product` give a product a live price. The LLM's reasons go to `notes` (the trace), never into
    the evidence. A failed LLM call leaves non-SKU listings unchecked."""
    notes = notes if notes is not None else []
    by_sku = {p.hit.sku.upper(): p.doc_id for p in products if p.hit.sku}
    known = {p.doc_id for p in products}
    out: dict[str, LiveListing] = {}
    to_judge = []
    for w in listings:
        base = {"cite_id": w["cite_id"], "title": w.get("title") or "", "url": w.get("url") or "", "store": w.get("merchant"),
                    "price": w.get("price"), "availability": w.get("availability")}
        if w["cite_id"] in blocked:
            out[w["cite_id"]] = LiveListing(**base, match="unchecked")
            continue
        sku_hit = next((by_sku[a] for a in extract_asins(_web(w)) if a in by_sku), None)
        if sku_hit:
            out[w["cite_id"]] = LiveListing(**base, product=sku_hit, match="sku")
        else:
            out[w["cite_id"]] = LiveListing(**base, match="unchecked")
            to_judge.append(w)
    failed = False
    if to_judge:
        try:
            verdicts, _ = judge_listings(products, to_judge)
            for cid, m in verdicts.items():
                matched = m.verdict == "same_product" and m.product in known
                out[cid] = out[cid].model_copy(update={"match": m.verdict, "product": m.product if matched else None})
                notes.append(f"{cid}: {m.verdict} ({m.reason})")
        except Exception as e:  # noqa: BLE001 - any LLM failure keeps SKU matches only
            log.warning("listing judge failed, SKU matches only: %s", e)
            notes.append(f"listing judge failed ({e.__class__.__name__}): only SKU matches used")
            failed = True
    for cid, x in list(out.items()):   # a matched price far from the catalog price is a used / resale / bundle listing
        cat = next((p.hit.price for p in products if p.doc_id == x.product), None)
        if x.match in ("sku", "same_product") and x.price is not None and cat:
            ratio = x.price / cat
            if not settings.live_price_low <= ratio <= settings.live_price_high:
                notes.append(f"{cid}: live ${x.price:,.2f} is {ratio:.2f}x the catalog price: not used")
                out[cid] = x.model_copy(update={"match": "unchecked", "product": None})
    live = [out[w["cite_id"]] for w in listings]
    not_found = []
    for doc in dict.fromkeys(w.get("for_product") for w in listings if w.get("for_product")):
        if any(x.product == doc and x.match in ("sku", "same_product") for x in live):
            continue
        mine = [w["cite_id"] for w in listings if w.get("for_product") == doc]
        reason = "blocked_by_guardrail" if mine and all(c in blocked for c in mine) else "tool_failed" if failed else "no_results"
        not_found.append(NotFound(task=f"price_check {doc}", reason=reason))
    return live, not_found


def legacy_reconciliations(evidence: Evidence) -> list[Reconciliation]:
    """The old Reconciliation records (E's evaluation reads them): one per catalog product."""
    out = []
    for p in evidence.products:
        w = next((x for x in evidence.live if x.product == p.doc_id and x.match in ("sku", "same_product")), None)
        out.append(Reconciliation(doc_id=p.doc_id, web_url=w.url if w else None, match_method=("sku" if w.match == "sku" else "llm") if w else "none",
                                  match_score=1.0 if w else 0.0, catalog_price=p.hit.price, live_price=w.price if w else None,
                                  live_availability=w.availability if w else None))
    return out
