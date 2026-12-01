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
    citations=["amz-e757234fce03", "W1"], live_url="https://shop.example.com/p/crayola", highlights=[])


def test_card_shows_what_a_shopper_needs():
    html = cards.product_card_html(CARD)
    for text in ["vc-card", "https://img.example.com/a.jpg", "Crayola Farm Animals Wooden Puzzle", "Crayola",
                 "$22.99", "★ 4.6 · 1,234 ratings", "3 years and up", "wood", "In stock"]:
        assert text in html, text
    assert 'href="https://shop.example.com/p/crayola"' in html and 'target="_blank"' in html
    assert 'rel="noopener"' in html


def test_card_leaves_ids_and_reasons_to_the_answer_and_table():
    html = cards.product_card_html(CARD)
    assert "amz-e757234fce03" not in html and "Wooden and nontoxic" not in html and "#1" not in html


def test_card_escapes_markup_in_text():
    html = cards.product_card_html(replace(CARD, title='<script>alert(1)</script> & "Toys"', brand="A&B <b>",
                                           why="<img src=x onerror=alert(1)>"))
    assert "<script>" not in html and "<b>" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html and "A&amp;B" in html


def test_live_price_shows_the_catalog_price_it_replaced():
    html = cards.product_card_html(CARD)
    assert "vc-conflict" in html and "live · was $19.99" in html
    html = cards.product_card_html(replace(CARD, conflict_note=None, price_label="2020 catalog"))
    assert "vc-conflict" not in html and "2020 catalog" in html


def test_missing_image_uses_placeholder_and_no_live_link():
    html = cards.product_card_html(replace(CARD, image_url=None, live_url=None))
    assert cards.PLACEHOLDER_IMAGE in html and "vc-live" not in html


def test_card_row_wraps_cards_in_rank_order():
    second = replace(CARD, rank=2, doc_id="amz-f6a84dcb920a", title="Small Foot Tool Belt")
    html = cards.card_row_html([CARD, second])
    assert html.startswith('<div class="vc-cards">') and html.count('class="vc-card"') == 2
    assert html.index("Crayola Farm") < html.index("Small Foot")


ROWS = [{"Product": "Crayola <Puzzle>", "Price": "$22.99", "Price source": "live · was $19.99", "Rating": "No rating",
         "Materials": "wood", "Age": "3 years and up", "Source": "Private + Live", "Citations": "amz-e757234fce03 W1"}]


def test_comparison_table_shows_private_doc_ids_and_escapes():
    html = cards.comparison_table_html(ROWS)
    assert html.startswith('<table class="vc-table">')
    for text in ["Product", "Price", "Rating", "Source", "Citation", "amz-e757234fce03", "No rating", "$22.99"]:
        assert text in html, text
    assert "Crayola &lt;Puzzle&gt;" in html and "<Puzzle>" not in html


def test_sources_line_lists_doc_ids_and_live_links():
    html = cards.sources_html([
        {"cite_id": "amz-e757234fce03", "kind": "private", "title": "Crayola", "url": None, "domain": ""},
        {"cite_id": "W1", "kind": "web", "title": "Shop", "url": "https://shop.example.com/p/x", "domain": "shop.example.com"},
    ])
    assert "amz-e757234fce03" in html and 'href="https://shop.example.com/p/x"' in html and "shop.example.com" in html


def test_safety_notice_shows_category_and_escaped_reply():
    decision = SafetyDecision(stage="input", action="block", category="chemical_mixing", reason="bleach+ammonia")
    html = cards.safety_notice_html(decision, "Never mix bleach and ammonia <danger>.")
    assert "vc-safety" in html and "chemical mixing" in html.lower()
    assert "&lt;danger&gt;" in html and "<danger>" not in html
    assert "Safety" in cards.safety_notice_html(None, "Blocked.")


def test_css_is_a_style_block():
    css = cards.css()
    assert css.startswith("<style>") and ".vc-card" in css and css.endswith("</style>")


def test_steps_line_is_one_collapsed_summary_with_plain_language_steps():
    from app.components.agent_panel import steps_html
    from voice_commerce import mocks
    from voice_commerce.schemas import Transcript, VoiceTurn

    turn = VoiceTurn(transcript=Transcript(text="wooden toy", backend="typed"),
                     result=mocks.mock_run_agent("wooden toy", "s1"), agent_latency_ms=6100)
    html = steps_html(turn)
    assert html.startswith('<details class="vc-steps">') and "<details open" not in html
    summary = html[html.index("<summary>"):html.index("</summary>")]
    assert "Searched the catalog and live prices" in summary and "6.1 s" in summary
    assert "Understood the request" in html and "rag.search" in html


def test_steps_line_escapes_html_in_summaries():
    from app.components.agent_panel import steps_html
    from voice_commerce.schemas import AgentResult, TraceEvent, Transcript, VoiceTurn

    r = AgentResult(run_id="x", session_id="s", transcript="t", answer_text="a", spoken_summary="a",
                    trace=[TraceEvent(node="router", latency_ms=410, summary='brand <iframe src="x"></iframe>')])
    html = steps_html(VoiceTurn(transcript=Transcript(text="t", backend="typed"), result=r))
    assert "<iframe" not in html and "&lt;iframe" in html


def test_card_shows_escaped_highlights():
    html = cards.product_card_html(replace(CARD, highlights=["Sustainable wood", "<b>Non-toxic</b>"]))
    assert 'class="vc-hl"' in html and "Sustainable wood" in html
    assert "&lt;b&gt;Non-toxic&lt;/b&gt;" in html and "<b>" not in html
    assert 'class="vc-hl"' not in cards.product_card_html(replace(CARD, highlights=[]))


def test_single_product_card_is_horizontal_and_escaped():
    html = cards.single_card_html(replace(CARD, title="Bears <Stacker>"))
    assert html.startswith('<div class="vc-hcard">') and "Bears &lt;Stacker&gt;" in html and "$22.99" in html


def test_caveats_and_follow_up_are_escaped():
    html = cards.caveats_html(["Live price is $22.99 <b>15%</b> above"])
    assert 'class="vc-caveat"' in html and "&lt;b&gt;15%&lt;/b&gt;" in html
    assert cards.caveats_html([]) == ""
    assert cards.follow_up_html("Want the <cheapest>?") == '<div class="vc-follow">Want the &lt;cheapest&gt;?</div>'


def test_progress_line_names_the_running_stage():
    html = cards.progress_html("agent")
    assert 'class="vc-progress"' in html and "Searching and writing the answer" in html
    assert "Transcribing" in cards.progress_html("asr") and "spoken answer" in cards.progress_html("tts")


def test_progress_line_for_an_unknown_stage_still_says_working():
    assert "Working" in cards.progress_html("something-new")


# ── Clickable cards and citations ───────────────────────────────────────────────────────────────
AMAZON = "https://www.amazon.com/dp/B07PL1C15D"


def test_card_title_opens_the_catalog_product_page():
    html = cards.product_card_html(replace(CARD, product_url=AMAZON, live_url=None))
    assert f'<a href="{AMAZON}" target="_blank" rel="noopener">Crayola Farm Animals Wooden Puzzle</a>' in html


def test_card_with_a_live_listing_links_both():
    html = cards.product_card_html(replace(CARD, product_url=AMAZON, live_store="eBay"))
    assert f'href="{AMAZON}"' in html and 'class="vc-live"' in html
    assert 'href="https://shop.example.com/p/crayola"' in html and "eBay" in html


def test_single_card_title_opens_the_catalog_product_page():
    assert f'href="{AMAZON}"' in cards.single_card_html(replace(CARD, product_url=AMAZON, live_url=None))


RECORD = {"cite_id": "amz-e757234fce03", "kind": "private", "title": "Crayola <Puzzle>", "url": AMAZON,
          "price": "$19.99 (Jan 2020 catalog)", "rating": "No rating", "age": "3 years and up", "materials": "wood",
          "features": "Handcrafted & sustainable", "reviews": ["My kid <loves> it"]}


def test_private_citation_opens_its_catalog_record():
    html = cards.comparison_table_html(ROWS, records={"amz-e757234fce03": RECORD})
    assert '<details class="vc-rec">' in html and "<summary" in html and "amz-e757234fce03" in html
    for text in ["$19.99 (Jan 2020 catalog)", "3 years and up", "Handcrafted &amp; sustainable", "My kid &lt;loves&gt; it",
                 f'href="{AMAZON}"']:
        assert text in html, text


def test_web_citation_is_a_link():
    web = {"cite_id": "W1", "kind": "web", "title": "Crayola · eBay", "url": "https://shop.example.com/x", "domain": "eBay"}
    html = cards.comparison_table_html(ROWS, records={"W1": web})
    assert '<a class="vc-cite" href="https://shop.example.com/x"' in html and "eBay" in html


def test_citations_without_records_stay_plain():
    assert '<span class="vc-cite">W1</span>' in cards.comparison_table_html(ROWS)


def test_private_source_pill_opens_its_record():
    html = cards.sources_html([RECORD])
    assert '<details class="vc-rec">' in html and "Handcrafted &amp; sustainable" in html


def test_progress_line_has_an_animated_mark_on_the_left():
    html = cards.progress_html("agent")
    assert html.index('class="vc-spark"') < html.index('class="vc-progress"') and 'aria-hidden="true"' in html


def test_progress_mark_survives_st_html_sanitizing():
    # st.html sanitizes its input and drops <svg>; the mark is plain spans drawn by CSS (styles.css .vc-petal)
    import re
    html = cards.progress_html("agent")
    mark = html[html.index('class="vc-spark"'):html.index('class="vc-progress"')]
    assert set(re.findall(r"<\s*([a-zA-Z]+)", mark)) <= {"span"} and mark.count('class="vc-petal') == 4
