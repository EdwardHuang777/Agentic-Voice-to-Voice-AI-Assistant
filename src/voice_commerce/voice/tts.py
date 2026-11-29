"""Text-to-speech via a hosted API. Owner: D (T0MYYY, internal to the voice pipeline).

synthesize(text: str, out_dir: Path | None = None) -> SpeechAudio

settings.tts_provider: 'openai' (settings.tts_model, default gpt-4o-mini-tts; settings.tts_voice),
'elevenlabs', or 'mock'. Enforce settings.tts_max_seconds (~15 s): measure the duration, trim at a
sentence boundary if needed. Cache by hash(text, provider, voice).

STUB STATUS: writes 0.5 s of silence (stdlib `wave`) so run_voice_turn works end to end today.
"""
from __future__ import annotations

import hashlib
import wave
from pathlib import Path

from voice_commerce.config import REPO_ROOT
from voice_commerce.schemas import SpeechAudio


def synthesize(text: str, out_dir: Path | None = None) -> SpeechAudio:
    # TODO(D · T0MYYY): hosted TTS. Mock with the final signature.
    out_dir = out_dir or REPO_ROOT / ".cache" / "tts"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"mock_{hashlib.sha1(text.encode()).hexdigest()[:10]}.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 8000)
    return SpeechAudio(path=str(path), format="wav", duration_s=0.5, backend="mock", text=text)
