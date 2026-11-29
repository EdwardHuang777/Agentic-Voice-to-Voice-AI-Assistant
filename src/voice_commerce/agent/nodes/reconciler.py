"""Reconciler node. Owner: C (Leo37257). Calls agent.reconcile.reconcile, then applies the display policy:

* user asked for live data AND the live listing matched confidently -> show the live price
  (price_source='catalog+live', both numbers kept);
* otherwise show the catalog price, labelled as the Jan 2020 listing price;
* every conflict (price drift > 10 % or out of stock) -> conflict_note.
"""
from __future__ import annotations

import time

from voice_commerce.agent.nodes._common import trace
from voice_commerce.agent.reconcile import reconcile
from voice_commerce.schemas import ProductHit, WebResult


def reconciler_node(state: dict) -> dict:
    t0 = time.perf_counter()
    hits = [ProductHit.model_validate(h) for h in state.get("rag_results", [])]
    web = [WebResult.model_validate({k: v for k, v in w.items() if k != "cite_id"}) for w in state.get("web_results", [])]
    cite_by_url = {w["url"]: w["cite_id"] for w in state.get("web_results", [])}
    merchant_by_url = {w["url"]: w.get("merchant") for w in state.get("web_results", [])}
    recs = reconcile(hits, web) if hits and web else []
    wants_live = bool((state.get("intent") or {}).get("needs_live_data"))
    display: dict[str, dict] = {}
    for h in hits:
        display[h.doc_id] = {"price": h.price, "price_source": "catalog", "catalog_price": h.price, "live_price": None,
                             "live_url": None, "availability": None, "conflict_note": None, "web_cite": None, "merchant": None}
    for r in recs:
        if r.match_method == "none":
            continue
        d = display[r.doc_id]
        d |= {"live_price": r.live_price, "live_url": r.web_url, "availability": r.live_availability,
              "conflict_note": r.note if r.conflict else None, "web_cite": cite_by_url.get(r.web_url),
              "merchant": merchant_by_url.get(r.web_url)}
        if wants_live and r.live_price is not None:
            d |= {"price": r.live_price, "price_source": "catalog+live"}
    matched = [r for r in recs if r.match_method != "none"]
    conflicts = [r for r in matched if r.conflict]
    summary = (f"{len(matched)}/{len(hits)} catalog product(s) matched a live listing; {len(conflicts)} conflict(s)"
               if web else "no live data to reconcile; catalog prices shown as 2020 listing prices")
    return {"reconciliations": [r.model_dump(mode="json") for r in recs], "display": display,
            "trace": trace(state, "reconciler", t0, summary, conflicts=[c.note for c in conflicts])}
