"""ASR adapter (D). The hosted API is the only thing faked: a stand-in client records the request
and returns a verbose_json-shaped response, so request shape and parsing are tested offline."""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import httpx
import openai
import pytest

from voice_commerce.config import settings
from voice_commerce.schemas import Transcript
from voice_commerce.voice import asr

WAV_BYTES = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32


class FakeTranscriptions:
    def __init__(self, response=None, error=None):
        self.calls: list[dict] = []
        self.response = response
        self.error = error

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def verbose_response():
    return SimpleNamespace(
        text=" Wooden toy for a three year old. ",
        language="english",
        duration=2.5,
        segments=[
            SimpleNamespace(start=0.0, end=1.2, text=" Wooden toy", no_speech_prob=0.01),
            SimpleNamespace(start=1.2, end=2.5, text=" for a three year old.", no_speech_prob=0.02),
        ],
    )


@pytest.fixture
def use(monkeypatch):
    """use(provider=..., model=..., response=..., error=...) -> FakeTranscriptions wired into asr."""

    def _use(provider="groq", model="whisper-large-v3-turbo", response=None, error=None, groq_key="test-key"):
        monkeypatch.setattr(asr, "settings", dataclasses.replace(
            settings, asr_provider=provider, asr_model=model, groq_api_key=groq_key))
        fake = FakeTranscriptions(response or verbose_response(), error)
        monkeypatch.setattr(asr, "_client", lambda provider: SimpleNamespace(audio=SimpleNamespace(transcriptions=fake)))
        return fake

    return _use


def test_mock_provider_needs_no_network(monkeypatch):
    monkeypatch.setattr(asr, "settings", dataclasses.replace(settings, asr_provider="mock"))
    monkeypatch.setattr(asr, "_client", lambda provider: pytest.fail("mock provider must not build a client"))
    t = asr.transcribe(WAV_BYTES)
    assert isinstance(t, Transcript) and t.backend == "mock" and t.text


def test_groq_request_asks_for_segment_timestamps_and_domain_vocabulary(use):
    fake = use()
    asr.transcribe(WAV_BYTES)
    call = fake.calls[0]
    assert call["model"] == "whisper-large-v3-turbo"
    assert call["response_format"] == "verbose_json"
    assert call["timestamp_granularities"] == ["segment"]
    assert call["language"] == "en"
    assert call["temperature"] == 0
    assert "LEGO" in call["prompt"] and "Melissa & Doug" in call["prompt"]
    name, data = call["file"]
    assert name.endswith(".wav") and data == WAV_BYTES


def test_verbose_response_becomes_transcript_with_segments(use):
    use()
    t = asr.transcribe(WAV_BYTES)
    assert t.text == "Wooden toy for a three year old."
    assert t.language == "english" and t.duration_s == 2.5
    assert [(s.start, s.end, s.text) for s in t.segments] == [
        (0.0, 1.2, "Wooden toy"), (1.2, 2.5, "for a three year old.")]
    assert t.backend == "groq" and t.model == "whisper-large-v3-turbo"
    assert t.latency_ms >= 0


@pytest.mark.parametrize("head, ext", [
    (b"RIFF\x00\x00\x00\x00WAVE", ".wav"),
    (b"ID3\x04\x00", ".mp3"),
    (b"\xff\xfb\x90\x00", ".mp3"),
    (b"\x00\x00\x00\x20ftypM4A ", ".m4a"),
    (b"\x1a\x45\xdf\xa3\x01", ".webm"),
    (b"OggS\x00\x02", ".ogg"),
    (b"fLaC\x00\x00", ".flac"),
])
def test_raw_bytes_get_a_filename_matching_their_format(use, head, ext):
    fake = use()
    asr.transcribe(head + b"\x00" * 64)
    assert fake.calls[0]["file"][0].endswith(ext)


def test_path_input_keeps_its_filename(use, tmp_path):
    clip = tmp_path / "accent_01.m4a"
    clip.write_bytes(b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 64)
    fake = use()
    asr.transcribe(clip)
    assert fake.calls[0]["file"][0] == "accent_01.m4a"


def test_missing_groq_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(asr, "settings", dataclasses.replace(settings, asr_provider="groq", groq_api_key=""))
    asr._client.cache_clear()
    with pytest.raises(asr.ASRError, match="GROQ_API_KEY"):
        asr.transcribe(WAV_BYTES)


def test_model_without_timestamps_falls_back_to_plain_json(use):
    fake = use(provider="openai", model="gpt-4o-transcribe",
               response=SimpleNamespace(text="hello there"))
    t = asr.transcribe(WAV_BYTES)
    call = fake.calls[0]
    assert call["response_format"] == "json" and "timestamp_granularities" not in call
    assert t.text == "hello there" and t.segments == [] and t.backend == "openai"


def test_api_failure_surfaces_as_asr_error(use):
    use(error=openai.APIConnectionError(request=httpx.Request("POST", "https://api.groq.com")))
    with pytest.raises(asr.ASRError, match="groq"):
        asr.transcribe(WAV_BYTES)


def test_empty_audio_is_rejected_before_any_api_call(use):
    fake = use()
    with pytest.raises(asr.ASRError, match="empty"):
        asr.transcribe(b"")
    assert fake.calls == []
