"""Storing a finished turn in session state. Owner: D (T0MYYY). No Streamlit import.

Streamlit can abort a script run at any Streamlit call when the user clicks something. So nothing here calls
Streamlit: once the pipeline returns, the turn is stored before control goes back to the page, and the input is
marked as consumed (mic/upload digest saved, pending text cleared) only after that. An aborted run therefore leaves
the input in place for the next rerun instead of losing the turn.
"""
from __future__ import annotations

from collections.abc import Callable, MutableMapping

from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import VoiceTurn
from voice_commerce.voice.asr import ASRError

log = get_logger(__name__)
ASR_FAILED = "Couldn't transcribe that recording. Type your question instead (details are in the app log)."


def commit_turn(state: MutableMapping, run: Callable[..., VoiceTurn], payload, *, speak: bool,
                digest_key: str | None = None, digest: str | None = None, clears_pending: bool = False) -> None:
    try:
        item: VoiceTurn | str = run(payload, session_id=state["session_id"], speak=speak)
    except ASRError as e:
        log.warning("ASR failed: %s", e)
        item = ASR_FAILED
    state["turns"].append(item)
    if digest_key:
        state[digest_key] = digest
    if clears_pending:
        state["pending_text"] = None
