"""D (T0MYYY)'s ONE exposed interface: one voice-to-voice turn, audio -> ASR -> agent -> TTS. Owner: D (T0MYYY).

Used by the Streamlit app and by E (lucylyx03)'s voice evaluation (the only programmatic consumer). Works headless.
Record -> Transcribe -> Process -> Synthesize -> Play  (INSTRUCTION.md "Implementation Guidance")

    run_voice_turn(audio, session_id="default", speak=True, *, on_stage=None, on_transcript=None) -> VoiceTurn
        audio: path or bytes (WAV/MP3/M4A/WebM/OGG/FLAC)
        on_stage: optional callback, called with "asr", "agent", "tts" right before each stage that runs
        on_transcript: optional callback, called with the Transcript as soon as ASR returns usable text, before
                       the agent runs (the app shows it while the agent works; scripts can ignore both)

App-only helper (not part of D (T0MYYY)'s interface; E (lucylyx03) does not use it):
    run_text_turn(text, session_id="default", speak=True, *, on_stage=None) -> VoiceTurn   # typed input

Behaviour on bad input or failures:
* Empty audio, a WAV that is shorter than MIN_SPEECH_S or silent, or a blank transcript: no agent call;
  the turn carries a spoken "please say that again" reply (transcript.text == "").
* ASR failure: raises voice.asr.ASRError (message is UI-safe), so the caller can fall back to text input.
* TTS failure: the text answer is still returned, with speech=None.
"""
from __future__ import annotations

import io
import time
import uuid
import wave
from array import array
from collections.abc import Callable
from pathlib import Path

from voice_commerce.agent.runner import run_agent
from voice_commerce.config import settings
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import AgentResult, TraceEvent, Transcript, VoiceTurn
from voice_commerce.voice.asr import transcribe
from voice_commerce.voice.tts import TTSError, synthesize

log = get_logger(__name__)

MIN_SPEECH_S = 0.3
SILENCE_PEAK = 0.01  # peak below 1% of full scale (about -40 dBFS) counts as silence
REPEAT_TEXT = "Sorry, I didn't catch that. Could you say it again?"
StageCallback = Callable[[str], None] | None
TranscriptCallback = Callable[[Transcript], None] | None


def _audio_bytes(audio: str | Path | bytes) -> bytes:
    return bytes(audio) if isinstance(audio, (bytes, bytearray)) else Path(audio).read_bytes()


def _unusable_reason(data: bytes) -> str | None:
    """Why the audio cannot contain a request, or None if it may. Only WAV (what the mic gives) is inspected."""
    if not data:
        return "empty audio"
    if not (data[:4] == b"RIFF" and data[8:12] == b"WAVE"):
        return None
    try:
        with wave.open(io.BytesIO(data)) as w:
            seconds = w.getnframes() / w.getframerate()
            width, frames = w.getsampwidth(), w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return None  # unusual WAV flavour: let the ASR provider decide
    if seconds < MIN_SPEECH_S:
        return f"audio too short ({seconds:.2f}s)"
    if width == 2:
        samples = array("h", frames)
        if not samples or max(map(abs, samples)) < SILENCE_PEAK * 32768:
            return "silence"
    return None


def _repeat_turn(transcript: Transcript, session_id: str, reason: str, speak: bool,
                 on_stage: StageCallback = None) -> VoiceTurn:
    log.info("voice turn %s: %s, asking the user to repeat", session_id, reason)
    result = AgentResult(
        run_id=uuid.uuid4().hex[:12], session_id=session_id, transcript="", answer_text=REPEAT_TEXT,
        spoken_summary=REPEAT_TEXT, trace=[TraceEvent(node="voice_input", summary=f"no request heard: {reason}")])
    speech, tts_ms = _speak(result.spoken_summary, speak, on_stage)
    return VoiceTurn(transcript=transcript, result=result, speech=speech,
                     asr_latency_ms=transcript.latency_ms, tts_latency_ms=tts_ms)


def _speak(text: str, speak: bool, on_stage: StageCallback = None):
    if not speak:
        return None, 0.0
    if on_stage:
        on_stage("tts")
    t0 = time.perf_counter()
    try:
        speech = synthesize(text)
    except TTSError as e:
        log.warning("TTS failed, returning text only: %s", e)
        speech = None
    return speech, (time.perf_counter() - t0) * 1000


def _agent_turn(transcript: Transcript, session_id: str, speak: bool, asr_ms: float,
                on_stage: StageCallback) -> VoiceTurn:
    if on_stage:
        on_stage("agent")
    t1 = time.perf_counter()
    result = run_agent(transcript.text, session_id=session_id)
    agent_ms = (time.perf_counter() - t1) * 1000
    speech, tts_ms = _speak(result.spoken_summary, speak, on_stage)
    return VoiceTurn(transcript=transcript, result=result, speech=speech,
                     asr_latency_ms=asr_ms, agent_latency_ms=agent_ms, tts_latency_ms=tts_ms)


def run_text_turn(text: str, session_id: str = "default", speak: bool = True, *,
                  on_stage: StageCallback = None) -> VoiceTurn:
    """Typed input from the app: same agent call and TTS failure rule as a voice turn, no ASR."""
    return _agent_turn(Transcript(text=text, backend="typed", model=""), session_id, speak, 0.0, on_stage)


def run_voice_turn(audio: str | Path | bytes, session_id: str = "default", speak: bool = True, *,
                   on_stage: StageCallback = None, on_transcript: TranscriptCallback = None) -> VoiceTurn:
    data = _audio_bytes(audio)
    reason = _unusable_reason(data)
    if reason:
        return _repeat_turn(Transcript(text="", backend=settings.asr_provider), session_id, reason, speak, on_stage)

    if on_stage:
        on_stage("asr")
    t0 = time.perf_counter()
    transcript = transcribe(data if isinstance(audio, (bytes, bytearray)) else audio)  # ASRError propagates
    asr_ms = (time.perf_counter() - t0) * 1000
    if not transcript.text.strip():
        transcript.text = ""
        transcript.latency_ms = transcript.latency_ms or asr_ms
        return _repeat_turn(transcript, session_id, "blank transcript", speak, on_stage)
    if on_transcript:
        on_transcript(transcript)
    return _agent_turn(transcript, session_id, speak, asr_ms, on_stage)
