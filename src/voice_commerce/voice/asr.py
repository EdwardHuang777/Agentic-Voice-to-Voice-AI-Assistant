"""Speech-to-text via a hosted API. Owner: D (T0MYYY, internal to the voice pipeline).

transcribe(audio: str | Path | bytes, language: str | None = "en") -> Transcript

settings.asr_provider: 'openai' (settings.asr_model, default whisper-1 with verbose_json for segment
timestamps) or 'mock'. Accepts WAV/MP3/M4A/WebM (Streamlit's st.audio_input gives WAV).

STUB STATUS: returns a fixed mock transcript so run_voice_turn works end to end today.
"""
from __future__ import annotations

from pathlib import Path

from voice_commerce.schemas import Transcript, TranscriptSegment

_MOCK_TEXT = "Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars."


def transcribe(audio: str | Path | bytes, language: str | None = "en") -> Transcript:
    # TODO(D · T0MYYY): hosted ASR. Mock with the final signature.
    return Transcript(text=_MOCK_TEXT, language="en", segments=[TranscriptSegment(start=0.0, end=4.0, text=_MOCK_TEXT)],
                      duration_s=4.0, backend="mock", model="mock")
