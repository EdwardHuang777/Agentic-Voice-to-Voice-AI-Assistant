"""Speech-to-text via a hosted API. Owner: D (T0MYYY, internal to the voice pipeline).

transcribe(audio: str | Path | bytes, language: str | None = "en") -> Transcript

settings.asr_provider (settings.asr_model empty = the provider default):
  'elevenlabs' (default) Scribe, scribe_v3 by default: word timestamps grouped into sentence segments,
               and the catalog keyterms in asr_keyterms.txt. Needs ELEVENLABS_API_KEY.
  'openai'     gpt-4o-mini-transcribe by default (no timestamps); whisper-1 returns segments. Needs OPENAI_API_KEY.
  'mock'       fixed transcript, no network (tests, offline UI work).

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
from voice_commerce.voice import _elevenlabs

log = get_logger(__name__)

_MOCK_TEXT = "Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars."
_DEFAULT_MODEL = {"elevenlabs": "scribe_v3", "openai": "gpt-4o-mini-transcribe", "mock": "mock"}
_KEYTERMS = [t.strip() for t in Path(__file__).with_name("asr_keyterms.txt").read_text(encoding="utf-8").splitlines()
             if t.strip()]
_SEGMENT_PAUSE_S = 0.8  # a silence this long also ends a segment


class ASRError(RuntimeError):
    """Transcription failed; the message is safe to show in the UI (never contains a key)."""


# ── input ────────────────────────────────────────────────────────────────────────────────────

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


# ── ElevenLabs Scribe ────────────────────────────────────────────────────────────────────────

def _segments_from_words(words: list[dict]) -> list[TranscriptSegment]:
    """Group Scribe's word timings into segments that end at . ? ! or at a long pause."""
    segments: list[TranscriptSegment] = []
    parts: list[str] = []
    start = end = None
    for word in words:
        kind = word.get("type")
        if kind == "spacing":
            gap = (word.get("end") or 0) - (word.get("start") or 0)
            if parts and gap >= _SEGMENT_PAUSE_S:
                segments.append(TranscriptSegment(start=start, end=end, text="".join(parts).strip()))
                parts, start = [], None
            elif parts:
                parts.append(word["text"])
            continue
        if kind != "word":
            continue  # audio events like (cough)
        if start is None:
            start = float(word["start"])
        end = float(word["end"])
        parts.append(word["text"])
        if word["text"].rstrip().endswith((".", "?", "!")):
            segments.append(TranscriptSegment(start=start, end=end, text="".join(parts).strip()))
            parts, start = [], None
    if parts:
        segments.append(TranscriptSegment(start=start, end=end, text="".join(parts).strip()))
    return segments


def _scribe(filename: str, data: bytes, model: str, language: str | None) -> Transcript:
    form = {"model_id": model, "timestamps_granularity": "word", "tag_audio_events": "false", "keyterms": _KEYTERMS}
    if language:
        form["language_code"] = language
    try:
        body = _elevenlabs.post("/v1/speech-to-text", data=form, files={"file": (filename, data)}).json()
    except _elevenlabs.ElevenLabsError as e:
        raise ASRError(str(e)) from e
    return Transcript(text=str(body.get("text", "")).strip(), language=body.get("language_code") or language,
                      segments=_segments_from_words(body.get("words") or []),
                      duration_s=body.get("audio_duration_secs"), backend="elevenlabs", model=model)


# ── OpenAI (alternative) ─────────────────────────────────────────────────────────────────────

@cache
def _openai_client():
    from openai import OpenAI

    try:
        return OpenAI(max_retries=1)  # reads OPENAI_API_KEY; one retry on transient errors
    except Exception as e:  # openai.OpenAIError when the key is missing
        raise ASRError(f"ASR_PROVIDER=openai needs OPENAI_API_KEY in .env ({e.__class__.__name__})") from e


def _openai(filename: str, data: bytes, model: str, language: str | None) -> Transcript:
    timestamps = model.startswith("whisper")
    kwargs = {"file": (filename, data), "model": model, "temperature": 0, "prompt": ", ".join(_KEYTERMS),
              "response_format": "verbose_json" if timestamps else "json"}
    if timestamps:
        kwargs["timestamp_granularities"] = ["segment"]
    if language:
        kwargs["language"] = language
    try:
        resp = _openai_client().audio.transcriptions.create(**kwargs)
    except ASRError:
        raise
    except Exception as e:
        raise ASRError(f"openai transcription failed: {e.__class__.__name__}: {e}") from e
    segments = [TranscriptSegment(start=float(s.start), end=float(s.end), text=str(s.text).strip())
                for s in (getattr(resp, "segments", None) or [])]
    return Transcript(text=str(resp.text).strip(), language=getattr(resp, "language", None) or language,
                      segments=segments, duration_s=getattr(resp, "duration", None), backend="openai", model=model)


_PROVIDERS = {"elevenlabs": _scribe, "openai": _openai}


def transcribe(audio: str | Path | bytes, language: str | None = "en") -> Transcript:
    provider = settings.asr_provider
    if provider == "mock":
        return Transcript(text=_MOCK_TEXT, language="en", duration_s=4.0, backend="mock", model="mock",
                          segments=[TranscriptSegment(start=0.0, end=4.0, text=_MOCK_TEXT)])
    if provider not in _PROVIDERS:
        raise ASRError(f"unknown ASR_PROVIDER {provider!r} ({' | '.join([*_PROVIDERS, 'mock'])})")
    filename, data = _as_file(audio)
    if not data:
        raise ASRError("audio is empty")
    model = settings.asr_model or _DEFAULT_MODEL[provider]
    t0 = time.perf_counter()
    try:
        transcript = _PROVIDERS[provider](filename, data, model, language)
    except ASRError as e:
        log.warning("ASR %s/%s failed: %s", provider, model, e)
        raise
    transcript.latency_ms = (time.perf_counter() - t0) * 1000
    return transcript


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m voice_commerce.voice.asr <audio file>")
    print(transcribe(sys.argv[1]).model_dump_json(indent=2))
