"""HTML product cards and safety notice (D (T0MYYY)): every text is escaped; missing data stays visibly missing."""
from __future__ import annotations

from dataclasses import replace

from app.components import cards
from app.components.view import CardView
from voice_commerce.schemas import SafetyDecision

CARD = CardView(
    rank=1, doc_id="amz-e757234fce03", title="Crayola Farm Animals Wooden Puzzle", brand="Crayola",
    image_url="https://img.example.com/a.jpg", price_text="$22.99", price_label="live · was $19.99",
    conflict_note="Live price $22.99 is 15.0% above the 2020 catalog price $19.99.",
    rating_text="★ 4.6 · 1,234 ratings", chips=["wood", "3 years and up", "In stock"],
    unit_price_text="$2.30 / piece", why="Wooden and nontoxic, for ages 3 and up.",
    citations=["amz-e757234fce03", "W1"], live_url="https://shop.example.com/p/crayola")


def test_card_shows_all_fields():
    html = cards.product_card_html(CARD)
    for text in ["vc-card", "https://img.example.com/a.jpg", "Crayola Farm Animals Wooden Puzzle", "Crayola",
                 "$22.99", "live · was $19.99", "★ 4.6 · 1,234 ratings", "wood", "3 years and up", "In stock",
                 "$2.30 / piece", "Wooden and nontoxic", "amz-e757234fce03", "W1"]:
        assert text in html, text
    assert 'class="vc-live"' in html and 'href="https://shop.example.com/p/crayola"' in html
    assert 'target="_blank"' in html and 'rel="noopener"' in html


def test_card_escapes_markup_in_text():
    html = cards.product_card_html(replace(CARD, title='<script>alert(1)</script> & "Toys"', brand="A&B <b>",
                                           why="<img src=x onerror=alert(1)>"))
    assert "<script>" not in html and "<b>" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html and "A&amp;B" in html


def test_conflict_badge_and_note():
    html = cards.product_card_html(CARD)
    assert "vc-conflict" in html and "15.0% above" in html
    html = cards.product_card_html(replace(CARD, conflict_note=None))
    assert "vc-conflict" not in html and "vc-note" not in html


def test_missing_image_uses_placeholder_and_no_live_link():
    html = cards.product_card_html(replace(CARD, image_url=None, live_url=None))
    assert cards.PLACEHOLDER_IMAGE in html and "vc-live" not in html


def test_card_row_wraps_cards_in_rank_order():
    second = replace(CARD, rank=2, doc_id="amz-f6a84dcb920a", title="Small Foot Tool Belt")
    html = cards.card_row_html([CARD, second])
    assert html.startswith('<div class="vc-cards">') and html.count('class="vc-card"') == 2
    assert html.index("Crayola Farm") < html.index("Small Foot")


def test_safety_notice_shows_category_and_escaped_reply():
    decision = SafetyDecision(stage="input", action="block", category="chemical_mixing", reason="bleach+ammonia")
    html = cards.safety_notice_html(decision, "Never mix bleach and ammonia <danger>.")
    assert "vc-safety" in html and "chemical mixing" in html.lower()
    assert "&lt;danger&gt;" in html and "<danger>" not in html
    assert "Safety" in cards.safety_notice_html(None, "Blocked.")


def test_css_is_a_style_block():
    css = cards.css()
    assert css.startswith("<style>") and ".vc-card" in css and css.endswith("</style>")


def test_agent_panel_timeline_escapes_html_in_summaries():
    from app.components.agent_panel import timeline_markdown
    from voice_commerce.schemas import TraceEvent

    md = timeline_markdown([TraceEvent(node="router", latency_ms=410, summary='brand <iframe src="x"></iframe> & $25'),
                            TraceEvent(node="planner<b>", latency_ms=900, summary="")])
    assert "<iframe" not in md and "&lt;iframe" in md and "<b>" not in md
    assert "\\$25" in md and "**router**" in md
