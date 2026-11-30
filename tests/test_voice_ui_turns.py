"""Committing a turn to session state (D (T0MYYY)): no Streamlit call sits between the pipeline returning and the
turn being stored, and the pending input is cleared only once the turn is stored."""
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
    return {"turns": [], "pending": None, "session_id": "s1", **kw}


def test_success_stores_the_turn_then_clears_the_pending_input():
    state = new_state(pending=("text", "wooden toy"))
    commit_turn(state, ok_run, "wooden toy", speak=False)
    assert len(state["turns"]) == 1 and state["pending"] is None


def test_interrupted_run_keeps_the_pending_input_for_the_next_rerun():
    class Interrupted(Exception):
        pass

    def interrupted(payload, *, session_id, speak):
        raise Interrupted

    state = new_state(pending=("voice", b"RIFF"))
    with pytest.raises(Interrupted):
        commit_turn(state, interrupted, b"RIFF", speak=False)
    assert state["turns"] == [] and state["pending"] == ("voice", b"RIFF")


def test_asr_failure_is_stored_as_a_message_without_provider_details():
    def failing(payload, *, session_id, speak):
        raise ASRError("openai transcription failed: AuthenticationError: Incorrect API key provided: sk-abc***wxyz")

    state = new_state(pending=("voice", b"RIFF"))
    commit_turn(state, failing, b"RIFF", speak=False)
    msg = state["turns"][0]
    assert isinstance(msg, str) and "Type your question" in msg
    assert "sk-" not in msg and "Incorrect API key" not in msg
    assert state["pending"] is None   # the same failing clip is not retried on every rerun


def test_progress_callbacks_are_passed_to_the_pipeline():
    got = {}

    def run(payload, *, session_id, speak, **callbacks):
        got.update(callbacks)
        return ok_run(payload, session_id=session_id, speak=speak)

    stage, heard = (lambda s: None), (lambda t: None)
    commit_turn(new_state(pending=("voice", b"RIFF")), run, b"RIFF", speak=True, on_stage=stage, on_transcript=heard)
    assert got == {"on_stage": stage, "on_transcript": heard}
