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
    assert view.card_views(rec_with(rating=None), {hit.doc_id: hit})[0].rating_text == "★ 4.6 · 1,234 ratings"
    assert view.card_views(rec_with(rating=4.6), {})[0].rating_text == "★ 4.6"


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
                                    price_per_piece=1.99, price_per_oz=None), {})[0]
    assert card.chips == ["wood", "3 years and up", "In stock"] and card.unit_price_text == "$1.99 / piece"
    card = view.card_views(rec_with(materials=[], age_range=None, availability=None,
                                    price_per_piece=None, price_per_oz=None), {})[0]
    assert card.chips == ["Stock unknown"] and card.unit_price_text is None
    card = view.card_views(rec_with(price_per_oz=0.5, price_per_piece=2.0, availability="limited"), {})[0]
    assert card.unit_price_text == "$0.50 / oz · $2.00 / piece" and card.chips[-1] == "Limited stock"


def test_answer_markdown_turns_citations_into_badges():
    assert view.answer_markdown("Pick [amz-e757234fce03] now [W1].") == \
        "Pick :gray-badge[amz-e757234fce03] now :blue-badge[W1]."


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


def test_should_process_audio_only_once_per_recording():
    assert view.should_process_audio(None, None) == (False, None)
    assert view.should_process_audio(b"", None) == (False, None)
    ok, d = view.should_process_audio(b"RIFF-one", None)
    assert ok and len(d) == 64
    assert view.should_process_audio(b"RIFF-one", d) == (False, d)
    ok2, d2 = view.should_process_audio(b"RIFF-two", d)
    assert ok2 and d2 != d


def test_clearing_the_widget_resets_so_the_same_clip_can_be_sent_again():
    ok, d = view.should_process_audio(b"RIFF-one", None)
    assert view.should_process_audio(None, d) == (False, None)
    assert view.should_process_audio(b"RIFF-one", None) == (True, d)


def test_rating_count_only_shown_next_to_its_own_rating():
    hit = ProductHit(**{**HITS[0], "rating": 2.1, "rating_count": 10})
    idx = {hit.doc_id: hit}
    assert view.card_views(rec_with(rating=4.0), idx)[0].rating_text == "★ 4.0"
    assert view.card_views(rec_with(rating=None), idx)[0].rating_text == "★ 2.1 · 10 ratings"
    assert view.card_views(rec_with(rating=2.1), idx)[0].rating_text == "★ 2.1 · 10 ratings"


def test_dollar_signs_are_escaped_so_markdown_does_not_render_math():
    assert view.md_text("between $12 and $25") == "between \\$12 and \\$25"
    assert view.answer_markdown("Now $22.99 [W1], was $19.99 [amz-e757234fce03].") == \
        "Now \\$22.99 :blue-badge[W1], was \\$19.99 :gray-badge[amz-e757234fce03]."
