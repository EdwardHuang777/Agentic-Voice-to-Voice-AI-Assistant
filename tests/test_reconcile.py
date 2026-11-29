from voice_commerce.agent.reconcile import extract_asins, reconcile
from voice_commerce.mocks import load_fixture, mock_web_search
from voice_commerce.schemas import ProductHit, RagSearchOutput, WebResult, WebSearchInput


def hits():
    return RagSearchOutput.model_validate(load_fixture("sample_rag_results.json")).results


def test_crayola_matches_by_sku_and_conflicts():
    web = mock_web_search(WebSearchInput(query="Crayola Farm Animals wooden puzzle price")).results
    recs = {r.doc_id: r for r in reconcile(hits(), web)}
    r = recs["amz-e757234fce03"]
    assert r.match_method == "sku" and r.match_score == 1.0
    assert (r.catalog_price, r.live_price) == (19.99, 22.99)
    assert r.conflict and "15%" in r.note
    assert recs["amz-f6a84dcb920a"].match_method == "none"


def test_out_of_stock_is_conflict():
    web = mock_web_search(WebSearchInput(query="small foot tool belt")).results
    r = next(x for x in reconcile(hits(), web) if x.doc_id == "amz-f6a84dcb920a")
    assert r.match_method in ("brand_title_fuzzy", "title_fuzzy") and r.conflict and "out of stock" in r.note


def test_no_conflict_within_10_percent():
    h = ProductHit(doc_id="amz-x", sku="B000000001", title="Foo Blocks", price=20.0)
    w = WebResult(title="Foo Blocks", url="https://x.example.com/dp/B000000001", price=21.5, availability="in_stock")
    r = reconcile([h], [w])[0]
    assert r.match_method == "sku" and not r.conflict


def test_one_to_one_and_unrelated_titles():
    h = [ProductHit(doc_id="a", title="Wooden Train Set 50 Piece", brand="Brio", price=30),
         ProductHit(doc_id="b", title="Wooden Train Set 50 Piece", brand="Brio", price=31)]
    w = [WebResult(title="Brio Wooden Train Set 50 Piece", url="https://s.example.com/1", price=30)]
    recs = reconcile(h, w)
    assert sum(r.match_method != "none" for r in recs) == 1
    assert reconcile(h[:1], [WebResult(title="Garden hose 50ft", url="https://s.example.com/2", price=9)])[0].match_method == "none"


def test_asin_extraction():
    w = WebResult(title="t", url="https://www.amazon.com/Some-Name/dp/B07PL1C15D?ref=x", snippet="")
    assert extract_asins(w) == {"B07PL1C15D"}
    assert extract_asins(WebResult(title="t", url="https://s.example.com/p/foo-B07PL1C15D")) == {"B07PL1C15D"}
