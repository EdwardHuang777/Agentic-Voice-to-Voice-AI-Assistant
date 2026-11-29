"""Committing a turn to session state (D (T0MYYY)): no Streamlit call sits between the pipeline returning and the
turn being stored, and the input is only marked as consumed once the turn is stored."""
from __future__ import annotations

import pytest

from app.components.turns import commit_turn
from voice_commerce import mocks
from voice_commerce.schemas import Transcript, VoiceTurn
from voice_commerce.voice.asr import ASRError


def ok_run(payload, *, session_id, speak):
    return VoiceTurn(transcript=Transcript(text=str(payload), backend="typed"),
                     result=mocks.mock_run_agent(str(payload), session_id))


def new_state(**kw):
    return {"turns": [], "last_mic_digest": None, "pending_text": None, "session_id": "s1", **kw}


def test_success_stores_the_turn_then_marks_the_input_consumed():
    state = new_state(pending_text="wooden toy")
    commit_turn(state, ok_run, "wooden toy", speak=False, clears_pending=True)
    assert len(state["turns"]) == 1 and state["pending_text"] is None
    state = new_state()
    commit_turn(state, ok_run, b"RIFF", speak=False, digest_key="last_mic_digest", digest="abc")
    assert len(state["turns"]) == 1 and state["last_mic_digest"] == "abc"


def test_interrupted_run_keeps_the_input_for_the_next_rerun():
    class Interrupted(Exception):
        pass

    def interrupted(payload, *, session_id, speak):
        raise Interrupted

    state = new_state(pending_text="wooden toy")
    with pytest.raises(Interrupted):
        commit_turn(state, interrupted, "wooden toy", speak=False, digest_key="last_mic_digest", digest="abc",
                    clears_pending=True)
    assert state["turns"] == [] and state["pending_text"] == "wooden toy" and state["last_mic_digest"] is None


def test_asr_failure_is_stored_as_a_message_without_provider_details():
    def failing(payload, *, session_id, speak):
        raise ASRError("openai transcription failed: AuthenticationError: Incorrect API key provided: sk-abc***wxyz")

    state = new_state()
    commit_turn(state, failing, b"RIFF", speak=False, digest_key="last_mic_digest", digest="abc")
    msg = state["turns"][0]
    assert isinstance(msg, str) and "Type your question" in msg
    assert "sk-" not in msg and "Incorrect API key" not in msg
    assert state["last_mic_digest"] == "abc"   # the same failing clip is not retried on every click
