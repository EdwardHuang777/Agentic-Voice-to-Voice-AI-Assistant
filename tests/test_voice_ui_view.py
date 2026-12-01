"""UI view model (D (T0MYYY)): AgentResult -> what the cards, table and sources panel show. No Streamlit."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.components import view
from voice_commerce.schemas import AgentResult, ProductHit, SafetyDecision

FIX = Path(__file__).parent / "fixtures"
RESULT = AgentResult.model_validate_json((FIX / "sample_agent_result.json").read_text())
HITS = json.loads((FIX / "sample_rag_results.json").read_text())["results"]
IMG = "https://images-na.ssl-images-amazon.com/images/I/51QdWv8MPSL.jpg"


def with_rag(result: AgentResult, hits: list[dict] | None) -> AgentResult:
    """Copy of `result` whose first rag.search call returned `hits` (None = no result recorded)."""
    r = result.model_copy(deep=True)
    for call in r.tool_calls:
        if call.tool == "rag.search":
            call.result = None if hits is None else {"results": hits}
            break
    return r


def rec_with(**changes) -> AgentResult:
    r = RESULT.model_copy(deep=True)
    r.recommendations = [r.recommendations[0].model_copy(update=changes)]
    return r


def test_turn_kind_cards_blocked_and_text():
    assert view.turn_kind(RESULT) == "cards"
    blocked = RESULT.model_copy(deep=True)
    blocked.safety = [SafetyDecision(stage="input", action="block", category="chemical_mixing", reason="x")]
    assert view.turn_kind(blocked) == "blocked" and view.blocking_decision(blocked).category == "chemical_mixing"
    empty = RESULT.model_copy(update={"recommendations": []})
    assert view.turn_kind(empty) == "text" and view.blocking_decision(empty) is None


def test_evidence_index_spans_turns_and_newest_wins():
    first, follow_up = with_rag(RESULT, HITS), with_rag(RESULT, None)
    index = view.evidence_index([first, follow_up])
    assert isinstance(index["amz-e757234fce03"], ProductHit)
    renamed = [{**HITS[0], "title": "Newer title"}]
    index = view.evidence_index([first, with_rag(RESULT, renamed)])
    assert index["amz-e757234fce03"].title == "Newer title"


def test_card_uses_earlier_turn_evidence_for_image_and_snippet():
    index = view.evidence_index([with_rag(RESULT, HITS), with_rag(RESULT, None)])
    card = view.card_views(with_rag(RESULT, None), index)[0]
    assert card.image_url == IMG and card.doc_id == "amz-e757234fce03"
    assert [c.rank for c in view.card_views(RESULT, index)] == [1, 2, 3]


@pytest.mark.parametrize("changes, price_text, label", [
    ({"price": 19.99, "price_source": "catalog", "catalog_price": 19.99}, "$19.99", "2020 catalog"),
    ({"price": 22.99, "price_source": "catalog+live", "catalog_price": 19.99}, "$22.99", "live · was $19.99"),
    ({"price": 22.99, "price_source": "catalog+live", "catalog_price": 22.99}, "$22.99", "live"),
    ({"price": 22.99, "price_source": "live", "catalog_price": None}, "$22.99", "live"),
    ({"price": None, "price_source": "catalog"}, "Price unavailable", "2020 catalog"),
])
def test_price_labels(changes, price_text, label):
    card = view.card_views(rec_with(**changes), {})[0]
    assert (card.price_text, card.price_label) == (price_text, label)


def test_rating_text_never_invents():
    assert view.card_views(rec_with(rating=None), {})[0].rating_text == "No rating"
    hit = ProductHit(**{**HITS[0], "rating": 4.6, "rating_count": 1234})
    assert view.card_views(rec_with(rating=None, rating_count=None), {hit.doc_id: hit})[0].rating_text == \
        "★ 4.6 · 1,234 Amazon ratings"
    assert view.card_views(rec_with(rating=4.6, rating_count=None), {})[0].rating_text == "★ 4.6 Amazon rating"
    assert view.card_views(rec_with(rating=4.6, rating_count=87), {})[0].rating_text == "★ 4.6 · 87 Amazon ratings"


@pytest.mark.parametrize("raw, want", [
    ("https://a.jpg|https://b.jpg", "https://a.jpg"),
    (" https://a.jpg | https://b.jpg", "https://a.jpg"),
    ("n/a", None),
    (None, None),
])
def test_image_url_takes_first_of_joined_urls_and_drops_non_http(raw, want):
    hit = ProductHit(**{**HITS[0], "image_url": raw})
    assert view.card_views(rec_with(), {hit.doc_id: hit})[0].image_url == want


def test_chips_and_unit_price():
    card = view.card_views(rec_with(materials=["wood"], age_range="3 years and up", availability="in_stock",
                                    price_per_piece=1.99, price_per_oz=None, highlights=[]), {})[0]
    assert card.chips == ["wood", "3 years and up", "In stock"] and card.unit_price_text == "$1.99 / piece"
    card = view.card_views(rec_with(materials=[], age_range=None, availability=None,
                                    price_per_piece=None, price_per_oz=None), {})[0]
    assert card.chips == [] and card.unit_price_text is None   # unknown stock shows nothing
    card = view.card_views(rec_with(price_per_oz=0.5, price_per_piece=2.0, availability="limited"), {})[0]
    assert card.unit_price_text == "$0.50 / oz · $2.00 / piece" and card.chips[-1] == "Limited stock"


def test_answer_markdown_turns_citations_into_source_pills():
    r = RESULT   # citations: three private doc ids, W1 = shop.example.com
    assert view.answer_markdown("Pick [amz-e757234fce03] now [W1].", r.citations) == \
        "Pick :gray-badge[Catalog] now :blue-badge[shop.example.com]."
    assert view.answer_markdown("Unknown [W9].", r.citations) == "Unknown :blue-badge[W9]."


def test_web_sources_show_the_store_not_the_shopping_domain():
    from voice_commerce.schemas import Citation
    cites = [Citation(cite_id="W2", kind="web", url="https://www.google.com/shopping/product/123",
                      title="Melissa & Doug Safari Wooden Chunky Puzzle · eBay - courage1037")]
    assert view.answer_markdown("Live now [W2].", cites) == "Live now :blue-badge[eBay - courage1037]."
    assert view.store_name(cites[0]) == "eBay - courage1037"
    r = RESULT.model_copy(update={"citations": cites})
    assert view.source_rows(r, {})[0]["domain"] == "eBay - courage1037"


def test_table_rows_and_source_rows_match_recommendations_and_citations():
    r = with_rag(RESULT, HITS)
    index = view.evidence_index([r])
    rows = view.table_rows(r, index)
    assert len(rows) == len(r.recommendations)
    assert set(rows[0]) == {"Image", "Product", "Price", "Price source", "Unit price", "Rating", "Materials", "Age",
                            "Availability", "Source", "Citations"}
    assert rows[0]["Source"] == "Private + Live"   # fixture rank 1 is catalog+live
    sources = view.source_rows(r, index)
    assert [s["cite_id"] for s in sources] == [c.cite_id for c in r.citations]
    private = next(s for s in sources if s["cite_id"] == "amz-e757234fce03")
    assert private["kind"] == "private" and private["snippet"] == HITS[0]["features_snippet"]
    web = next(s for s in sources if s["kind"] == "web")
    assert web["url"] and web["domain"] == "shop.example.com"


def test_rating_count_only_shown_next_to_its_own_rating():
    hit = ProductHit(**{**HITS[0], "rating": 2.1, "rating_count": 10})
    idx = {hit.doc_id: hit}
    assert view.card_views(rec_with(rating=4.0, rating_count=None), idx)[0].rating_text == "★ 4.0 Amazon rating"
    assert view.card_views(rec_with(rating=None, rating_count=None), idx)[0].rating_text == "★ 2.1 · 10 Amazon ratings"
    assert view.card_views(rec_with(rating=2.1, rating_count=None), idx)[0].rating_text == "★ 2.1 · 10 Amazon ratings"


def test_dollar_signs_are_escaped_so_markdown_does_not_render_math():
    assert view.md_text("between $12 and $25") == "between \\$12 and \\$25"
    assert view.answer_markdown("Now $22.99 [W1], was $19.99 [amz-e757234fce03].", RESULT.citations) == \
        "Now \\$22.99 :blue-badge[shop.example.com], was \\$19.99 :gray-badge[Catalog]."


# ── presentation fields from the agent (display, answer_lead, caveats, follow_up, highlights) ──

def test_display_comes_from_the_agent_when_set():
    assert view.display_of(RESULT.model_copy(update={"display": "single_product"})) == "single_product"
    assert view.display_of(RESULT.model_copy(update={"display": "comparison"})) == "comparison"


def test_display_falls_back_when_the_agent_did_not_set_it():
    assert view.display_of(RESULT.model_copy(update={"display": None})) == "products"
    assert view.display_of(RESULT.model_copy(update={"display": None, "recommendations": []})) == "text"
    blocked = RESULT.model_copy(deep=True, update={"display": None})
    blocked.safety = [SafetyDecision(stage="input", action="block", category="chemical_mixing")]
    assert view.display_of(blocked) == "safety"


def test_product_layouts_without_products_become_text():
    assert view.display_of(RESULT.model_copy(update={"display": "products", "recommendations": []})) == "text"


def test_lead_is_the_answer_lead_and_falls_back_to_answer_text():
    assert view.lead_markdown(RESULT).startswith("My top pick is the **Crayola")
    assert ":gray-badge[Catalog]" in view.lead_markdown(RESULT)
    no_lead = RESULT.model_copy(update={"answer_lead": ""})
    assert view.lead_markdown(no_lead) == view.answer_markdown(RESULT.answer_text, RESULT.citations)


def test_card_carries_at_most_two_highlights():
    card = view.card_views(rec_with(highlights=["Sustainable wood", "Non-toxic", "extra"]), {})[0]
    assert card.highlights == ["Sustainable wood", "Non-toxic"]


def test_meta_line_leaves_materials_to_the_highlights_when_there_are_some():
    rec = dict(materials=["wood", "sustainable wood"], age_range="3 years and up", availability="in_stock")
    assert view.card_views(rec_with(**rec, highlights=["Sustainable wood"]), {})[0].chips == ["3 years and up", "In stock"]
    assert view.card_views(rec_with(**rec, highlights=[]), {})[0].chips == ["wood", "sustainable wood", "3 years and up",
                                                                              "In stock"]
def test_card_carries_the_catalog_url_and_the_live_store():
    r = with_rag(RESULT, HITS)
    card = view.card_views(r, view.evidence_index([r]))[0]
    assert card.product_url == HITS[0]["product_url"] and card.live_store == "shop.example.com"


def test_records_describe_each_citation():
    r = with_rag(RESULT, HITS)
    rec = view.citation_records(r, view.evidence_index([r]))
    private = rec["amz-e757234fce03"]
    assert private["kind"] == "private" and private["url"] == HITS[0]["product_url"]
    assert private["price"] == "$19.99 (Jan 2020 catalog)" and private["age"] == "3 years and up"
    assert private["features"] == HITS[0]["features_snippet"] and private["reviews"] == []
    assert rec["W1"]["kind"] == "web" and rec["W1"]["url"].startswith("https://shop.example.com/")


def test_lead_without_tokens_gets_pills_from_citations():
    from voice_commerce.schemas import Citation
    r = RESULT.model_copy(update={"answer_lead": "Top pick below.", "citations": [
        Citation(cite_id="amz-1", kind="private", title="Puzzle", doc_id="amz-1"),
        Citation(cite_id="amz-2", kind="private", title="Puzzle 2", doc_id="amz-2"),
        Citation(cite_id="W1", kind="web", title="Safari Puzzle · Booksy Galore", url="https://g.co/x")]})
    md = view.lead_markdown(r)
    assert md.startswith("Top pick below.") and md.count(":gray-badge[Catalog]") == 1 and ":blue-badge[Booksy Galore]" in md
    assert "[amz-1]" not in md
