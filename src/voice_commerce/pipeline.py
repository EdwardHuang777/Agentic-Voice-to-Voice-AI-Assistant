"""D (T0MYYY)'s ONE exposed interface: one voice-to-voice turn, audio -> ASR -> agent -> TTS. Owner: D (T0MYYY).

Used by the Streamlit app and by E (lucylyx03)'s voice evaluation (the only programmatic consumer).
Record -> Transcribe -> Process -> Synthesize -> Play  (INSTRUCTION.md "Implementation Guidance")

STUB STATUS: works end to end today on the ASR/TTS mocks and the run_agent stub.
"""
from __future__ import annotations

import time
from pathlib import Path

from voice_commerce.agent.runner import run_agent
from voice_commerce.schemas import VoiceTurn


def run_voice_turn(audio: str | Path | bytes, session_id: str = "default", speak: bool = True) -> VoiceTurn:
    from voice_commerce.voice.asr import transcribe  # imported lazily: loading ASR/TTS models is slow
    from voice_commerce.voice.tts import synthesize

    t0 = time.perf_counter()
    transcript = transcribe(audio)
    t1 = time.perf_counter()
    result = run_agent(transcript.text, session_id=session_id)
    t2 = time.perf_counter()
    speech = synthesize(result.spoken_summary) if speak else None
    t3 = time.perf_counter()
    return VoiceTurn(
        transcript=transcript,
        result=result,
        speech=speech,
        asr_latency_ms=(t1 - t0) * 1000,
        agent_latency_ms=(t2 - t1) * 1000,
        tts_latency_ms=(t3 - t2) * 1000,
    )
