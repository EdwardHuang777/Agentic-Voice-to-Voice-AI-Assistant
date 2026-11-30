"""Storing a finished turn in session state. Owner: D (T0MYYY). No Streamlit import.

Streamlit can abort a script run at any Streamlit call when the user clicks something. So nothing here calls
Streamlit: once the pipeline returns, the turn is stored before control goes back to the page, and the input is
cleared from `state["pending"]` only after that. An aborted run therefore leaves the input in place for the next
rerun instead of losing the turn.
"""
from __future__ import annotations

from collections.abc import Callable, MutableMapping

from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import VoiceTurn
from voice_commerce.voice.asr import ASRError

log = get_logger(__name__)
ASR_FAILED = "Couldn't transcribe that recording. Type your question instead (details are in the app log)."


def commit_turn(state: MutableMapping, run: Callable[..., VoiceTurn], payload, *, speak: bool,
                **callbacks: Callable) -> None:
    """`callbacks` (on_stage, on_transcript) go to the pipeline so the page can show progress while it runs."""
    try:
        item: VoiceTurn | str = run(payload, session_id=state["session_id"], speak=speak, **callbacks)
    except ASRError as e:
        log.warning("ASR failed: %s", e)
        item = ASR_FAILED
    state["turns"].append(item)
    state["pending"] = None
