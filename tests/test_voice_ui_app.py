"""The Streamlit app end to end (D (T0MYYY)), offline: mock ASR/TTS (conftest) and the fixture agent result."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from voice_commerce import config, mocks, pipeline
from voice_commerce.schemas import AgentResult

APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")


@pytest.fixture
def fixture_agent(monkeypatch):
    monkeypatch.setattr(pipeline, "run_agent", mocks.mock_run_agent)


def start() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def ask(at: AppTest, text: str) -> AppTest:
    at.chat_input[0].set_value(text).run()
    assert not at.exception, at.exception
    return at


def all_text(at: AppTest) -> str:
    parts = []
    for kind in ("markdown", "caption", "info", "warning", "error", "html", "metric"):
        for el in getattr(at, kind):
            parts.append(str(getattr(el, "value", "")) + str(getattr(el, "label", "")))
    return "\n".join(parts)


def test_page_loads_with_one_composer_and_no_turns(fixture_agent):
    at = start()
    assert len(at.chat_input) == 1 and len(at.chat_message) == 0
    assert len(at.tabs) == 0   # evaluation is its own page now, not a tab


def test_agent_steps_are_one_collapsed_line_inside_the_answer(fixture_agent):
    at = ask(start(), "wooden toy")
    assert any('class="vc-steps"' in str(h.value) for h in at.html)
    assert len(at.expander) == 0 and len(at.toggle) == 0


def test_typed_question_is_not_read_aloud(fixture_agent):
    at = ask(start(), "wooden toy")
    assert len(at.get("audio")) == 0


def test_typed_question_renders_cards_and_agent_panel(fixture_agent):
    at = ask(start(), "wooden toy for a 3 year old under 25")
    assert len(at.chat_message) == 2
    assert any('class="vc-card"' in str(h.value) for h in at.html)
    text = all_text(at)
    for step in ("Checked the request is safe", "Understood the request", "Planned the search", "Wrote the answer"):
        assert step in text, step
    assert "input_guard" not in text   # internal node names stay out of the UI


def test_second_question_appends_a_turn(fixture_agent):
    at = ask(ask(start(), "wooden toy"), "which one is cheapest?")
    assert len(at.chat_message) == 4


def test_agent_apology_result_renders_without_exception(monkeypatch):
    def apology(text, session_id="default"):
        return AgentResult(run_id="x1", session_id=session_id, transcript=text,
                           answer_text="Sorry, something went wrong on my side.", spoken_summary="Sorry.")

    monkeypatch.setattr(pipeline, "run_agent", apology)
    at = ask(start(), "hi")
    assert "Sorry, something went wrong" in all_text(at)
    assert not any('class="vc-card"' in str(h.value) for h in at.html)


def test_new_conversation_clears_turns(fixture_agent):
    at = ask(start(), "wooden toy")
    at.sidebar.button[0].click().run()
    assert len(at.chat_message) == 0


def test_config_panel_never_shows_keys(fixture_agent, monkeypatch):
    secret = "sk-test-SECRET-123456"
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, elevenlabs_api_key=secret, cohere_api_key=secret, serper_api_key=secret))
    at = ask(start(), "wooden toy")
    assert secret not in all_text(at)
    ev = AppTest.from_string("from app.components.eval_tab import render_eval_tab\nrender_eval_tab()",
                             default_timeout=30)
    ev.run()
    assert secret not in all_text(ev) and "LLM" in all_text(ev)


def test_evaluation_page_shows_sample_banner():
    at = AppTest.from_string(
        "import tempfile\nfrom pathlib import Path\nfrom app.components.eval_tab import render_eval_tab\n"
        "render_eval_tab(results_dir=Path(tempfile.mkdtemp()))",  # an empty results dir, so a published summary.json does not break this
        default_timeout=30)
    at.run()
    assert not at.exception and any("Sample data" in str(i.value) for i in at.info)


def html_of(at: AppTest) -> str:
    return "\n".join(str(h.value) for h in at.html)


def test_answer_lead_replaces_the_long_list_and_shows_caveat_and_follow_up(fixture_agent):
    at = ask(start(), "wooden toy")
    text = all_text(at)
    assert "My top pick is the" in text                       # answer_lead
    assert "Here are three wooden toys" not in text           # the long answer_text is not repeated
    assert "15% above the 2020 catalog price" in html_of(at)  # caveat
    assert "Want the cheapest option instead?" in html_of(at)  # follow_up
    assert 'class="vc-hl"' in html_of(at)                     # highlights on the cards


def test_single_product_layout_shows_one_horizontal_card(monkeypatch):
    def single(text, session_id="default"):
        r = mocks.mock_run_agent(text, session_id)
        return r.model_copy(update={"display": "single_product", "recommendations": r.recommendations[2:3]})

    monkeypatch.setattr(pipeline, "run_agent", single)
    html = html_of(ask(start(), "which one is cheapest?"))
    assert 'class="vc-hcard"' in html and 'class="vc-table"' not in html and 'class="vc-cards"' not in html


def test_comparison_layout_puts_the_table_before_the_cards(monkeypatch):
    def comparison(text, session_id="default"):
        return mocks.mock_run_agent(text, session_id).model_copy(update={"display": "comparison"})

    monkeypatch.setattr(pipeline, "run_agent", comparison)
    html = html_of(ask(start(), "compare them"))
    assert html.index('class="vc-table"') < html.index('class="vc-cards"')


def test_result_without_presentation_fields_renders_as_before(monkeypatch):
    def old(text, session_id="default"):
        return mocks.mock_run_agent(text, session_id).model_copy(
            update={"display": None, "answer_lead": "", "caveats": [], "follow_up": ""})

    monkeypatch.setattr(pipeline, "run_agent", old)
    at = ask(start(), "wooden toy")
    assert "Here are three wooden toys" in all_text(at) and 'class="vc-cards"' in html_of(at)
