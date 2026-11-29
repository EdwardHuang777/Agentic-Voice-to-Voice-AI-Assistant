"""Text-to-speech via a hosted API. Owner: D (T0MYYY, internal to the voice pipeline).

synthesize(text: str, out_dir: Path | None = None) -> SpeechAudio

settings.tts_provider (empty settings.tts_model / tts_voice = the provider default):
  'elevenlabs' (default) eleven_flash_v2_5 with voice JBFqnCBsd6RMkjVDRZzb. Needs ELEVENLABS_API_KEY.
  'openai'     gpt-4o-mini-tts with voice alloy; speaking style from tts_instructions.txt (not for tts-1*).
               Needs OPENAI_API_KEY.
  'mock'       silence lasting 0.4 s per word, no network (tests, offline UI work).

Every backend returns 24 kHz 16-bit mono PCM, which is written as a WAV here, so the duration is exact.
* Text is sanitized first: markdown, citation tokens ([amz-…], [W1]) and URLs are never read aloud.
* Budget: if the audio is longer than settings.tts_max_seconds, the text is cut at a sentence boundary
  (a word boundary if one sentence is already too long) and re-synthesized.
* Cache: .cache/tts/<hash(provider, model, voice, style, text)>.wav, so replays and demos are free.

CLI: python -m voice_commerce.voice.tts "Hello from the shopping assistant."
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import time
import wave
from collections.abc import Callable
from functools import cache
from pathlib import Path

from voice_commerce.config import REPO_ROOT, settings
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import SpeechAudio
from voice_commerce.voice import _elevenlabs

log = get_logger(__name__)

SAMPLE_RATE = 24000
_STYLE = Path(__file__).with_name("tts_instructions.txt").read_text(encoding="utf-8").strip()
_MOCK_SECONDS_PER_WORD = 0.4
_MAX_ATTEMPTS = 3
_DEFAULTS = {  # provider -> (model, voice)
    "elevenlabs": ("eleven_flash_v2_5", "JBFqnCBsd6RMkjVDRZzb"),
    "openai": ("gpt-4o-mini-tts", "alloy"),
    "mock": ("mock", "mock"),
}


class TTSError(RuntimeError):
    """Synthesis failed; the caller still has the text answer (the message never contains a key)."""


# ── sanitizing and trimming ──────────────────────────────────────────────────────────────────

_CITATION = re.compile(r"\s*\[(?:amz-[0-9a-f]+|W\d+)\]")
_URL = re.compile(r"https?://\S+")
_MARKDOWN = re.compile(r"[*`]+|^\s{0,3}#+\s*|^\s*[-•]\s+", re.MULTILINE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def sanitize_for_speech(text: str) -> str:
    text = _CITATION.sub("", text)
    text = _URL.sub("", text)
    text = _MARKDOWN.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def _shorten(text: str, ratio: float) -> str:
    """Keep about `ratio` of the words (with a 5% margin): whole sentences if possible."""
    words = text.split()
    target = max(1, math.floor(len(words) * ratio * 0.95))
    kept: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        if len(" ".join(kept + [sentence]).split()) > target:
            break
        kept.append(sentence)
    return " ".join(kept) if kept else " ".join(words[:target])


# ── backends: (text, model, voice) -> 24 kHz 16-bit mono PCM ─────────────────────────────────

@cache
def _openai_client():
    from openai import OpenAI

    try:
        return OpenAI(max_retries=1)  # reads OPENAI_API_KEY; one retry on transient errors
    except Exception as e:  # openai.OpenAIError when the key is missing
        raise TTSError(f"TTS_PROVIDER=openai needs OPENAI_API_KEY in .env ({e.__class__.__name__})") from e


def _openai_pcm(text: str, model: str, voice: str) -> bytes:
    kwargs = {"model": model, "voice": voice, "input": text, "response_format": "pcm"}
    if not model.startswith("tts-1"):
        kwargs["instructions"] = _STYLE
    return _openai_client().audio.speech.create(**kwargs).content


def _elevenlabs_pcm(text: str, model: str, voice: str) -> bytes:
    try:
        return _elevenlabs.post(f"/v1/text-to-speech/{voice}", params={"output_format": f"pcm_{SAMPLE_RATE}"},
                                json={"text": text, "model_id": model}).content
    except _elevenlabs.ElevenLabsError as e:
        raise TTSError(str(e)) from e


def _mock_pcm(text: str, model: str, voice: str) -> bytes:
    return b"\x00\x00" * int(len(text.split()) * _MOCK_SECONDS_PER_WORD * SAMPLE_RATE)


_BACKENDS: dict[str, Callable[[str, str, str], bytes]] = {
    "elevenlabs": _elevenlabs_pcm, "openai": _openai_pcm, "mock": _mock_pcm}


# ── synthesis ────────────────────────────────────────────────────────────────────────────────

def _write_wav(path: Path, pcm: bytes) -> float:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return len(pcm) / 2 / SAMPLE_RATE


def _wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def synthesize(text: str, out_dir: Path | None = None) -> SpeechAudio:
    provider = settings.tts_provider
    backend = _BACKENDS.get(provider)
    if backend is None:
        raise TTSError(f"unknown TTS_PROVIDER {provider!r} ({' | '.join(_BACKENDS)})")
    default_model, default_voice = _DEFAULTS.get(provider, ("", ""))
    model, voice = settings.tts_model or default_model, settings.tts_voice or default_voice
    spoken = sanitize_for_speech(text)
    if not spoken:
        raise TTSError("nothing to speak after removing citations and URLs")

    out_dir = out_dir or REPO_ROOT / ".cache" / "tts"
    out_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{provider}\x1f{model}\x1f{voice}\x1f{_STYLE}\x1f{spoken}".encode()).hexdigest()[:16]
    path, meta = out_dir / f"{key}.wav", out_dir / f"{key}.json"

    t0 = time.perf_counter()
    if path.exists() and meta.exists():
        spoken = json.loads(meta.read_text(encoding="utf-8"))["text"]
        duration = _wav_seconds(path)
    else:
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                pcm = backend(spoken, model, voice)
            except TTSError:
                raise
            except Exception as e:
                log.warning("TTS %s/%s failed: %s", provider, model, e.__class__.__name__)
                raise TTSError(f"{provider} TTS failed: {e.__class__.__name__}: {e}") from e
            duration = len(pcm) / 2 / SAMPLE_RATE
            if duration <= settings.tts_max_seconds:
                break
            if attempt == _MAX_ATTEMPTS:  # keep the last audio and the text it actually says
                log.warning("TTS still %.1fs after %d attempts; keeping it", duration, attempt)
                break
            shorter = _shorten(spoken, settings.tts_max_seconds / duration)
            log.info("TTS %.1fs > %.0fs budget: trimmed %d -> %d words", duration, settings.tts_max_seconds,
                     len(spoken.split()), len(shorter.split()))
            spoken = shorter
        _write_wav(path, pcm)
        meta.write_text(json.dumps({"text": spoken}), encoding="utf-8")
    return SpeechAudio(path=str(path), format="wav", duration_s=round(duration, 3), backend=provider,
                       voice=voice, text=spoken, latency_ms=(time.perf_counter() - t0) * 1000)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('usage: python -m voice_commerce.voice.tts "text to speak"')
    print(synthesize(sys.argv[1]).model_dump_json(indent=2))
