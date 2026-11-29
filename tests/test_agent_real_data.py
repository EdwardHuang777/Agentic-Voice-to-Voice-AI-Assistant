"""Behaviour needed for the real MCP server and real catalog scores (handoff from B). Offline."""
from voice_commerce.agent.nodes.critic import deterministic_checks
from voice_commerce.agent.nodes.finalize import build_caveats
from voice_commerce.agent.nodes.retriever import relevance
from voice_commerce.agent.reconcile import reconcile
from voice_commerce.schemas import ProductHit, WebResult


def hit(score, reasons=("vector", "bm25")):
    return {"doc_id": "amz-aaaaaaaaaaaa", "score": score, "match_reasons": list(reasons)}


def test_relevance_gate_uses_a_thresholds_and_only_with_vectors():
    assert relevance([hit(0.41)]) == "not_carried"
    assert relevance([hit(0.41), hit(0.60)]) == "ok"          # the best score across the hits counts
    assert relevance([hit(0.48)]) == "weak" and relevance([hit(0.55)]) == "ok"
    assert relevance([hit(0.05, ("bm25",))]) == "ok"           # BM25-only scores are not calibrated
    assert relevance([]) == "ok"


def test_outlier_resale_price_is_not_used_as_the_live_price():
    p = ProductHit(doc_id="amz-1", sku="B000000001", title="Melissa & Doug Safari Wooden Chunky Puzzle", brand="Melissa & Doug", price=9.99)
    cheap = WebResult(title="Melissa & Doug Safari Wooden Chunky Puzzle - used", url="https://x.com/1", price=1.40)
    real = WebResult(title="Melissa & Doug Safari Wooden Chunky Puzzle", url="https://x.com/2", price=10.49, merchant="Target")
    rec = reconcile([p], [cheap, real])[0]
    assert rec.web_url == "https://x.com/2" and rec.live_price == 10.49 and not rec.conflict
    assert reconcile([p], [cheap])[0].match_method == "none"


def test_caveat_when_search_worked_but_nothing_matched():
    recs = [{"doc_id": "amz-1", "title": "Old Wooden Puzzle Of Many Pieces", "conflict_note": None}]
    st = {"tool_calls": [{"tool": "web.search", "ok": True}], "reconciliations": [{"doc_id": "amz-1", "match_method": "none"}]}
    assert any("No current US listing found" in c for c in build_caveats(st, recs))
    st["reconciliations"] = [{"doc_id": "amz-1", "match_method": "sku"}]
    assert not any("No current US listing" in c for c in build_caveats(st, recs))


def test_in_stock_claim_needs_a_listing_that_says_so():
    ev = [{"doc_id": "amz-aaaaaaaaaaaa", "title": "t", "price": 9.99}]
    base = {"answer_text": "It is in stock at Target [W1] [amz-aaaaaaaaaaaa].", "spoken_summary": "ok", "answer_lead": "",
            "recommendations": [{"doc_id": "amz-aaaaaaaaaaaa", "price": 9.99}]}
    assert deterministic_checks({**base, "web_results": [{"cite_id": "W1", "availability": None}]}, ev)["unsupported"]
    assert not deterministic_checks({**base, "web_results": [{"cite_id": "W1", "availability": "in_stock"}]}, ev)["unsupported"]


def test_cheapest_followup_is_one_product_even_if_the_llm_picks_three():
    from voice_commerce.agent.nodes.answerer import AnswerDraft, Pick, build_outputs
    ev = [{"doc_id": f"amz-00000000000{i}", "title": f"t{i}", "price": p} for i, p in enumerate([13.46, 9.99, 7.99])]
    draft = AnswerDraft(answer_text="x", spoken_summary="y", picks=[Pick(doc_id=h["doc_id"]) for h in ev])
    state = {"intent": {"task": "follow_up", "constraints": {"sort_preference": "cheapest"}}}
    recs, _ = build_outputs(state, ev, draft)
    assert [r["price"] for r in recs] == [7.99]
    recs, _ = build_outputs({"intent": {"task": "product_search", "constraints": {}}}, ev, draft)
    assert len(recs) == 3


def test_no_results_wording_keeps_budget_and_age_after_a_relaxed_retry():
    from voice_commerce.agent.nodes.answerer import no_results_answer
    c = {"intent": {"constraints": {"budget_max": 1, "child_age_years": 4}}}
    assert "under $1" in no_results_answer({**c, "relevance": "not_carried", "relaxed": ["category"]})
    assert "anything in our catalog that matches" in no_results_answer({"relevance": "not_carried"})
