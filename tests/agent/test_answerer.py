"""Answerer: structured picks; cards, citations, answer_text and caveats built in code from the evidence."""
from voice_commerce.agent import replies
from voice_commerce.agent.nodes.answerer import (
    answer_schema,
    answerer_node,
    build_caveats,
    build_citations,
    build_recommendations,
    compose_answer_text,
    fallback_answer,
)
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
    Evidence,
    EvidenceProduct,
    LiveListing,
    Need,
    NeedCheck,
    NotFound,
    ProductHit,
    RouterOutput,
    Strategy,
)

TITLE = "Melissa & Doug Safari Wooden Chunky Puzzle (Preschool, Chunky Wooden Pieces, 8 Pieces)"


def _evidence(price=9.99, live=(), not_found=(), relaxed=(), extra=()):
    hit = ProductHit(doc_id="amz-1", sku="B00TEST001", title=TITLE, brand="Melissa & Doug", price=price, rating=4.9, rating_count=6299,
                     materials=["wood"], age_range="2-4 years", product_url="https://amazon.com/dp/B00TEST001")
    prods = [EvidenceProduct(doc_id="amz-1", hit=hit, found_for="candidates")] + list(extra)
    return Evidence(products=prods, live=list(live), not_found=list(not_found), relaxed=list(relaxed))


def _one_pick(why="Chunky wooden pieces."):
    return AnswerOutput(outcome="recommend", picks=[AnswerPick(product="amz-1", why=why)], lead="Top pick below.")


W1 = LiveListing(cite_id="W1", product="amz-1", title="Safari Wooden Chunky Puzzle", url="https://g.co/x", store="Booksy Galore",
                 price=12.99, availability=None, match="same_product")


def test_prices_on_cards_come_from_evidence_not_text():
    a = _one_pick().model_copy(update={"lead": "Great pick at $1.00!"})
    recs = build_recommendations(a, _evidence(price=9.99), wants_live=False)
    assert (recs[0].price, recs[0].price_source, recs[0].rating, recs[0].rating_count) == (9.99, "catalog", 4.9, 6299)
    assert recs[0].highlights and recs[0].why == "Chunky wooden pieces."


def test_answer_text_is_composed_with_citations():
    a = _one_pick()
    text = compose_answer_text(a, build_recommendations(a, _evidence(), False))
    assert text.startswith("Top pick below.") and "[amz-1]" in text and "$9.99" in text


def test_live_price_used_only_when_asked_and_matched():
    rec = build_recommendations(_one_pick(), _evidence(live=[W1]), wants_live=True)[0]
    assert (rec.price, rec.catalog_price, rec.price_source, rec.citations, rec.live_url) == (12.99, 9.99, "catalog+live", ["amz-1", "W1"], "https://g.co/x")
    assert build_recommendations(_one_pick(), _evidence(live=[W1]), wants_live=False)[0].price == 9.99
    unsure = W1.model_copy(update={"match": "unsure", "product": None})
    assert build_recommendations(_one_pick(), _evidence(live=[unsure]), wants_live=True)[0].price_source == "catalog"


def test_citations_name_the_store():
    recs = build_recommendations(_one_pick(), _evidence(live=[W1]), True)
    cites = build_citations(recs, _evidence(live=[W1]))
    assert [(c.cite_id, c.kind) for c in cites] == [("amz-1", "private"), ("W1", "web")] and cites[1].title.endswith("· Booksy Galore")


def test_none_fit_has_no_recommendations():
    assert build_recommendations(AnswerOutput(outcome="none_fit", lead="Nothing fits."), _evidence(), False) == []


def test_at_most_three_picks_and_no_duplicates():
    extra = [EvidenceProduct(doc_id=f"amz-{i}", hit=ProductHit(doc_id=f"amz-{i}", title=f"Toy {i}", price=5.0), found_for="candidates") for i in range(2, 6)]
    a = AnswerOutput(outcome="recommend", picks=[AnswerPick(product=d) for d in ("amz-1", "amz-1", "amz-2", "amz-3", "amz-4")])
    assert [r.doc_id for r in build_recommendations(a, _evidence(extra=extra), False)] == ["amz-1", "amz-2", "amz-3"]


def test_caveats_from_evidence():
    r = RouterOutput(task="find_products", needs=[Need(id="n2", dimension="other", label="eco", relation="prefers", value="eco-friendly", strength="preference", quote="eco-friendly")])
    ev = _evidence(live=[W1], relaxed=["n2"])
    recs = build_recommendations(_one_pick(), ev, True)
    cav = build_caveats(ev, recs, [NeedCheck(product="amz-1", need="n2", status="unknown")], r)
    assert any("$12.99" in c and "$9.99" in c for c in cav) and any("eco-friendly" in c for c in cav)
    ev2 = _evidence(not_found=[NotFound(task="price_check amz-1", reason="no_results")])
    assert any("No current listing" in c for c in build_caveats(ev2, build_recommendations(_one_pick(), ev2, True), [], r))


def test_schema_limits_picks_to_evidence():
    S = answer_schema(["amz-1"])
    assert S(outcome="recommend", picks=[{"product": "amz-1"}]).picks[0].product == "amz-1"


def _state(**kw):
    r = RouterOutput(task="find_products", needs=[Need(id="n1", dimension="price", relation="at_most", number=15, strength="must", quote="under $15")])
    return {"router": r.model_dump(), "strategy": Strategy(catalog_search=True, criteria=["rating", "price"]).model_dump(),
            "evidence": _evidence().model_dump(), "masked": "a puzzle under $15", "history": [], "trace": [], **kw}


def test_answerer_node_uses_the_llm(fake_llm):
    fake_llm["AnswerOutput"] = _one_pick()
    out = answerer_node(_state())
    assert out["answer"]["outcome"] == "recommend" and out["recommendations"][0]["doc_id"] == "amz-1"
    assert "under $15" in fake_llm["_seen"][-1][1]


def test_answerer_degrades_to_evidence_cards(fake_llm):
    fake_llm["AnswerOutput"] = RuntimeError("timeout")
    out = answerer_node(_state())
    assert out["recommendations"][0]["doc_id"] == "amz-1" and out["answer"]["lead"].startswith("Here is 1 option")
    assert out["trace"][-1]["data"]["degraded"]


def test_no_evidence_needs_no_llm(fake_llm):
    fake_llm["AnswerOutput"] = AssertionError("not called")
    out = answerer_node(_state(evidence=Evidence(not_found=[NotFound(task="candidates", reason="low_relevance")]).model_dump()))
    assert out["answer"]["outcome"] == "none_fit" and out["answer"]["lead"] == replies.NOT_CARRIED and out["recommendations"] == []


def test_fallback_answer_takes_evidence_order():
    a = fallback_answer(_evidence(), RouterOutput(task="find_products"))
    assert [p.product for p in a.picks] == ["amz-1"] and a.outcome == "recommend"
