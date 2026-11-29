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
    for step in ("Checked the request is safe", "Understood the request", "Planned the search",
                 "Checked prices, citations and constraints"):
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
        "from app.components.eval_tab import render_eval_tab\nrender_eval_tab()", default_timeout=30)
    at.run()
    assert not at.exception and any("Sample data" in str(i.value) for i in at.info)
