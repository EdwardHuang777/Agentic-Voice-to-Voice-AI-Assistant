"""Reconciliation: SKU matches in code, everything else judged by the LLM; only 'same product' gives a live price."""
from voice_commerce.agent.nodes.reconcile import legacy_reconciliations, reconcile_listings
from voice_commerce.schemas import Evidence, EvidenceProduct, ListingMatch, NotFound, ProductHit, ReconcileOutput


def _prod(doc, sku=None, price=9.99):
    return EvidenceProduct(doc_id=doc, hit=ProductHit(doc_id=doc, sku=sku, title="Melissa & Doug Safari Wooden Chunky Puzzle", price=price), found_for="referenced")


def _listing(cite, url="https://www.google.com/shopping/x", for_product="amz-1", price=12.99):
    return {"cite_id": cite, "title": "Safari Wooden Chunky Puzzle", "url": url, "snippet": "", "price": price, "merchant": "Booksy Galore",
            "availability": None, "for_product": for_product}


def test_sku_match_skips_the_llm(fake_llm):
    fake_llm["ReconcileOutput"] = AssertionError("must not be called")
    live, nf = reconcile_listings([_prod("amz-1", sku="B000TEST01")], [_listing("W1", url="https://x.com/dp/B000TEST01")], set())
    assert live[0].match == "sku" and live[0].product == "amz-1" and live[0].store == "Booksy Galore" and nf == []


def test_same_product_counts(fake_llm):
    fake_llm["ReconcileOutput"] = ReconcileOutput(matches=[ListingMatch(listing="W1", product="amz-1", verdict="same_product", reason="same 8-piece puzzle")])
    live, nf = reconcile_listings([_prod("amz-1")], [_listing("W1")], set())
    assert (live[0].match, live[0].product, live[0].price) == ("same_product", "amz-1", 12.99) and nf == []


def test_only_same_product_counts(fake_llm):
    fake_llm["ReconcileOutput"] = ReconcileOutput(matches=[ListingMatch(listing="W1", product="amz-1", verdict="different_product", reason="peg puzzle")])
    live, nf = reconcile_listings([_prod("amz-1")], [_listing("W1")], set())
    assert live[0].match == "different_product" and live[0].product is None
    assert nf == [NotFound(task="price_check amz-1", reason="no_results")]


def test_all_listings_blocked_go_to_not_found(fake_llm):
    fake_llm["ReconcileOutput"] = AssertionError("blocked listings never reach the LLM")
    live, nf = reconcile_listings([_prod("amz-1")], [_listing("W1")], {"W1"})
    assert live[0].match == "unchecked" and nf == [NotFound(task="price_check amz-1", reason="blocked_by_guardrail")]


def test_reconcile_degrades_to_sku_only(fake_llm):
    fake_llm["ReconcileOutput"] = RuntimeError("timeout")
    live, nf = reconcile_listings([_prod("amz-1", sku="B000TEST01"), _prod("amz-2")],
                                  [_listing("W1", url="https://x.com/dp/B000TEST01"), _listing("W2", for_product="amz-2")], set())
    assert [x.match for x in live] == ["sku", "unchecked"] and nf == [NotFound(task="price_check amz-2", reason="tool_failed")]


def test_llm_reason_is_not_in_the_evidence(fake_llm):
    fake_llm["ReconcileOutput"] = ReconcileOutput(matches=[ListingMatch(listing="W1", product="amz-1", verdict="same_product", reason="SECRET-REASON")])
    live, _ = reconcile_listings([_prod("amz-1")], [_listing("W1")], set())
    assert "SECRET-REASON" not in live[0].model_dump_json()


def test_legacy_reconciliations():
    ev = Evidence(products=[_prod("amz-1"), _prod("amz-2")])
    live, _ = reconcile_listings([_prod("amz-1", sku="B000TEST01")], [_listing("W1", url="https://x.com/dp/B000TEST01")], set())
    rec = legacy_reconciliations(ev.model_copy(update={"live": live}))
    assert [(r.doc_id, r.match_method) for r in rec] == [("amz-1", "sku"), ("amz-2", "none")]


def _same(price, doc="amz-1"):
    return ReconcileOutput(matches=[ListingMatch(listing="W1", product=doc, verdict="same_product", reason="same")])


def test_price_far_below_the_catalog_price_is_not_used(fake_llm):
    fake_llm["ReconcileOutput"] = _same(3.00)       # 30% of $9.99: a used or part listing
    live, nf = reconcile_listings([_prod("amz-1")], [_listing("W1", price=3.00)], set())
    assert live[0].match == "unchecked" and live[0].product is None
    assert nf == [NotFound(task="price_check amz-1", reason="no_results")]


def test_price_far_above_the_catalog_price_is_not_used(fake_llm):
    fake_llm["ReconcileOutput"] = _same(40.0)       # 4x: a bundle or another pack
    live, nf = reconcile_listings([_prod("amz-1")], [_listing("W1", price=40.0)], set())
    assert live[0].match == "unchecked" and nf


def test_sku_match_is_range_checked_too(fake_llm):
    live, nf = reconcile_listings([_prod("amz-1", sku="B000TEST01")], [_listing("W1", url="https://x.com/dp/B000TEST01", price=2.0)], set())
    assert live[0].match == "unchecked" and nf


def test_price_inside_the_range_is_kept(fake_llm):
    fake_llm["ReconcileOutput"] = _same(12.99)      # 130%
    live, nf = reconcile_listings([_prod("amz-1")], [_listing("W1", price=12.99)], set())
    assert live[0].match == "same_product" and live[0].price == 12.99 and nf == []
    fake_llm["ReconcileOutput"] = _same(29.0)       # just under 3x
    assert reconcile_listings([_prod("amz-1")], [_listing("W1", price=29.0)], set())[0][0].match == "same_product"


def test_no_catalog_price_skips_the_range_check(fake_llm):
    fake_llm["ReconcileOutput"] = _same(2.0)
    live, _ = reconcile_listings([_prod("amz-1", price=None)], [_listing("W1", price=2.0)], set())
    assert live[0].match == "same_product"
