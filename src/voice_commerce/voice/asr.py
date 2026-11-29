"""Speech-to-text via a hosted API. Owner: D (internal to the voice pipeline).

transcribe(audio: str | Path | bytes, language: str | None = "en") -> Transcript

settings.asr_provider:
  'groq'   (default) whisper-large-v3-turbo on Groq's OpenAI-compatible endpoint; needs GROQ_API_KEY.
  'openai' whisper-1 (or gpt-4o-*-transcribe, which return no segment timestamps); needs OPENAI_API_KEY.
  'mock'   fixed transcript, no network (tests, offline UI work).

Whisper models are asked for verbose_json with segment timestamps. The vocabulary hint sent as `prompt`
lives in asr_vocabulary.txt (catalog brands and shopping terms), which helps brand names and accents.
Accepts WAV/MP3/M4A/WebM/OGG/FLAC as a path or raw bytes (st.audio_input gives WAV bytes).

CLI: python -m voice_commerce.voice.asr clip.wav
"""
from __future__ import annotations

import sys
import time
from functools import cache
from pathlib import Path

from voice_commerce.config import settings
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import Transcript, TranscriptSegment

log = get_logger(__name__)

_MOCK_TEXT = "Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars."
_BASE_URLS = {"groq": "https://api.groq.com/openai/v1", "openai": None}
_VOCABULARY = (Path(__file__).with_name("asr_vocabulary.txt")).read_text(encoding="utf-8").strip()


class ASRError(RuntimeError):
    """Transcription failed; the message is safe to show in the UI (never contains a key)."""


@cache
def _client(provider: str):
    from openai import OpenAI

    if provider == "groq":
        if not settings.groq_api_key:
            raise ASRError("ASR_PROVIDER=groq needs GROQ_API_KEY in .env")
        return OpenAI(api_key=settings.groq_api_key, base_url=_BASE_URLS["groq"], max_retries=1)
    try:
        return OpenAI(max_retries=1)  # reads OPENAI_API_KEY; one retry on transient errors
    except Exception as e:  # openai.OpenAIError when the key is missing
        raise ASRError(f"ASR_PROVIDER=openai needs OPENAI_API_KEY in .env ({e.__class__.__name__})") from e


def _sniff_extension(data: bytes) -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return ".wav"
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return ".mp3"
    if data[4:8] == b"ftyp":
        return ".m4a"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    if data[:4] == b"OggS":
        return ".ogg"
    if data[:4] == b"fLaC":
        return ".flac"
    return ".wav"


def _as_file(audio: str | Path | bytes) -> tuple[str, bytes]:
    if isinstance(audio, (bytes, bytearray)):
        data = bytes(audio)
        return f"speech{_sniff_extension(data)}", data
    path = Path(audio)
    return path.name, path.read_bytes()


def transcribe(audio: str | Path | bytes, language: str | None = "en") -> Transcript:
    provider, model = settings.asr_provider, settings.asr_model
    if provider == "mock":
        return Transcript(text=_MOCK_TEXT, language="en", duration_s=4.0, backend="mock", model="mock",
                          segments=[TranscriptSegment(start=0.0, end=4.0, text=_MOCK_TEXT)])
    if provider not in _BASE_URLS:
        raise ASRError(f"unknown ASR_PROVIDER {provider!r} (groq | openai | mock)")

    filename, data = _as_file(audio)
    if not data:
        raise ASRError("audio is empty")

    timestamps = "whisper" in model
    kwargs = {"file": (filename, data), "model": model, "temperature": 0, "prompt": _VOCABULARY,
              "response_format": "verbose_json" if timestamps else "json"}
    if timestamps:
        kwargs["timestamp_granularities"] = ["segment"]
    if language:
        kwargs["language"] = language

    t0 = time.perf_counter()
    try:
        resp = _client(provider).audio.transcriptions.create(**kwargs)
    except ASRError:
        raise
    except Exception as e:
        log.warning("ASR %s/%s failed: %s", provider, model, e.__class__.__name__)
        raise ASRError(f"{provider} transcription failed: {e.__class__.__name__}: {e}") from e
    latency_ms = (time.perf_counter() - t0) * 1000

    segments = [TranscriptSegment(start=float(s.start), end=float(s.end), text=str(s.text).strip())
                for s in (getattr(resp, "segments", None) or [])]
    return Transcript(text=str(resp.text).strip(), language=getattr(resp, "language", None) or language,
                      segments=segments, duration_s=getattr(resp, "duration", None),
                      backend=provider, model=model, latency_ms=latency_ms)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m voice_commerce.voice.asr <audio file>")
    print(transcribe(sys.argv[1]).model_dump_json(indent=2))
