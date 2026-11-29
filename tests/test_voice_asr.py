"""ASR adapter (D · T0MYYY). Only the network is faked: ElevenLabs requests go through a real httpx client on an
httpx.MockTransport, OpenAI requests through a stand-in SDK client. Request shape and parsing are tested offline."""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import httpx
import openai
import pytest

from voice_commerce.config import settings
from voice_commerce.schemas import Transcript
from voice_commerce.voice import _elevenlabs, asr

WAV_BYTES = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32


def w(text, start, end, type_="word"):
    return {"text": text, "start": start, "end": end, "type": type_, "logprob": -0.1}


SCRIBE_RESPONSE = {
    "language_code": "eng", "language_probability": 0.99, "audio_duration_secs": 3.0,
    "text": "Wooden toy. For a three year old.",
    "words": [w("Wooden", 0.0, 0.5), w(" ", 0.5, 0.6, "spacing"), w("toy.", 0.6, 1.1),
              w(" ", 1.1, 1.5, "spacing"), w("(cough)", 1.2, 1.4, "audio_event"),
              w("For", 1.5, 1.7), w(" ", 1.7, 1.7, "spacing"), w("a", 1.7, 1.8), w(" ", 1.8, 1.8, "spacing"),
              w("three", 1.8, 2.1), w(" ", 2.1, 2.1, "spacing"), w("year", 2.1, 2.4), w(" ", 2.4, 2.4, "spacing"),
              w("old.", 2.4, 2.9)],
}


@pytest.fixture
def scribe(monkeypatch):
    """scribe(*responses) -> list of captured httpx.Requests; responses are (status, json) served in order."""

    def _scribe(*responses, model="", key="test-key"):
        monkeypatch.setattr(asr, "settings", dataclasses.replace(settings, asr_provider="elevenlabs", asr_model=model))
        monkeypatch.setattr(_elevenlabs, "settings", dataclasses.replace(settings, elevenlabs_api_key=key))
        queue, seen = list(responses or [(200, SCRIBE_RESPONSE)]), []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            status, body = queue.pop(0) if len(queue) > 1 else queue[0]
            return httpx.Response(status, json=body)

        monkeypatch.setattr(_elevenlabs, "_transport", httpx.MockTransport(handler))
        return seen

    return _scribe


def form_fields(request: httpx.Request) -> list[tuple[str, str]]:
    """(name, value) pairs of the non-file multipart fields, in order."""
    boundary = request.headers["content-type"].split("boundary=")[1].encode()
    out = []
    for part in request.content.split(b"--" + boundary):
        head, _, body = part.partition(b"\r\n\r\n")
        if b'name="' in head and b"filename=" not in head:
            name = head.split(b'name="')[1].split(b'"')[0].decode()
            out.append((name, body.rstrip(b"\r\n").decode()))
    return out


def test_mock_provider_needs_no_network(monkeypatch):
    monkeypatch.setattr(asr, "settings", dataclasses.replace(settings, asr_provider="mock"))
    monkeypatch.setattr(_elevenlabs, "_transport", None)
    t = asr.transcribe(WAV_BYTES)
    assert isinstance(t, Transcript) and t.backend == "mock" and t.text


def test_scribe_request_asks_for_word_timestamps_and_catalog_keyterms(scribe):
    seen = scribe()
    asr.transcribe(WAV_BYTES)
    req = seen[0]
    assert req.method == "POST" and req.url.path == "/v1/speech-to-text"
    assert req.headers["xi-api-key"] == "test-key"
    fields = form_fields(req)
    assert ("model_id", "scribe_v3") in fields
    assert ("language_code", "en") in fields
    assert ("timestamps_granularity", "word") in fields
    assert ("tag_audio_events", "false") in fields
    keyterms = [v for k, v in fields if k == "keyterms"]
    assert "Melissa & Doug" in keyterms and "LEGO" in keyterms and all(len(k) <= 50 for k in keyterms)
    assert b'filename="speech.wav"' in req.content


def test_scribe_model_comes_from_settings_when_set(scribe):
    seen = scribe(model="scribe_v2")
    t = asr.transcribe(WAV_BYTES)
    assert ("model_id", "scribe_v2") in form_fields(seen[0]) and t.model == "scribe_v2"


def test_scribe_words_become_sentence_segments_without_audio_events(scribe):
    scribe()
    t = asr.transcribe(WAV_BYTES)
    assert t.text == "Wooden toy. For a three year old."
    assert [(s.start, s.end, s.text) for s in t.segments] == [
        (0.0, 1.1, "Wooden toy."), (1.5, 2.9, "For a three year old.")]
    assert t.language == "eng" and t.duration_s == 3.0
    assert t.backend == "elevenlabs" and t.model == "scribe_v3" and t.latency_ms >= 0


def test_scribe_long_pause_also_starts_a_new_segment(scribe):
    body = {**SCRIBE_RESPONSE, "text": "wooden toy under twenty five",
            "words": [w("wooden", 0.0, 0.4), w(" ", 0.4, 0.4, "spacing"), w("toy", 0.4, 0.8),
                      w(" ", 0.8, 2.0, "spacing"), w("under", 2.0, 2.3), w(" ", 2.3, 2.3, "spacing"),
                      w("twenty", 2.3, 2.6), w(" ", 2.6, 2.6, "spacing"), w("five", 2.6, 2.9)]}
    scribe((200, body))
    t = asr.transcribe(WAV_BYTES)
    assert [s.text for s in t.segments] == ["wooden toy", "under twenty five"]


def test_scribe_transient_error_is_retried_once(scribe):
    seen = scribe((503, {"detail": "busy"}), (200, SCRIBE_RESPONSE))
    t = asr.transcribe(WAV_BYTES)
    assert len(seen) == 2 and t.text


def test_scribe_persistent_error_surfaces_as_asr_error(scribe):
    seen = scribe((503, {"detail": "busy"}))
    with pytest.raises(asr.ASRError, match="503"):
        asr.transcribe(WAV_BYTES)
    assert len(seen) == 2


def test_rejected_key_is_reported_as_a_key_problem(scribe):
    seen = scribe((401, {"detail": {"status": "invalid_api_key"}}))
    with pytest.raises(asr.ASRError, match="ELEVENLABS_API_KEY"):
        asr.transcribe(WAV_BYTES)
    assert len(seen) == 1


def test_missing_elevenlabs_key_fails_before_any_request(scribe):
    seen = scribe(key="")
    with pytest.raises(asr.ASRError, match="ELEVENLABS_API_KEY"):
        asr.transcribe(WAV_BYTES)
    assert seen == []


@pytest.mark.parametrize("head, ext", [
    (b"RIFF\x00\x00\x00\x00WAVE", ".wav"),
    (b"ID3\x04\x00", ".mp3"),
    (b"\xff\xfb\x90\x00", ".mp3"),
    (b"\x00\x00\x00\x20ftypM4A ", ".m4a"),
    (b"\x1a\x45\xdf\xa3\x01", ".webm"),
    (b"OggS\x00\x02", ".ogg"),
    (b"fLaC\x00\x00", ".flac"),
])
def test_raw_bytes_get_a_filename_matching_their_format(scribe, head, ext):
    seen = scribe()
    asr.transcribe(head + b"\x00" * 64)
    assert f'filename="speech{ext}"'.encode() in seen[0].content


def test_path_input_keeps_its_filename(scribe, tmp_path):
    clip = tmp_path / "accent_01.m4a"
    clip.write_bytes(b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 64)
    seen = scribe()
    asr.transcribe(clip)
    assert b'filename="accent_01.m4a"' in seen[0].content


def test_empty_audio_is_rejected_before_any_request(scribe):
    seen = scribe()
    with pytest.raises(asr.ASRError, match="empty"):
        asr.transcribe(b"")
    assert seen == []


# ── OpenAI (alternative provider) ────────────────────────────────────────────────────────────

class FakeTranscriptions:
    def __init__(self, response=None, error=None):
        self.calls: list[dict] = []
        self.response, self.error = response, error

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def use_openai(monkeypatch):
    def _use(model, response=None, error=None):
        monkeypatch.setattr(asr, "settings", dataclasses.replace(settings, asr_provider="openai", asr_model=model))
        fake = FakeTranscriptions(response, error)
        monkeypatch.setattr(asr, "_openai_client", lambda: SimpleNamespace(audio=SimpleNamespace(transcriptions=fake)))
        return fake

    return _use


def test_openai_defaults_to_a_current_model_with_keyterms_as_prompt(use_openai):
    fake = use_openai("", response=SimpleNamespace(text=" hello there "))
    t = asr.transcribe(WAV_BYTES)
    call = fake.calls[0]
    assert call["model"] == "gpt-4o-mini-transcribe" and call["response_format"] == "json"
    assert "timestamp_granularities" not in call and "LEGO" in call["prompt"] and call["language"] == "en"
    assert t.text == "hello there" and t.segments == [] and t.backend == "openai"


def test_openai_whisper_model_returns_segments(use_openai):
    resp = SimpleNamespace(text="Wooden toy.", language="english", duration=1.2,
                           segments=[SimpleNamespace(start=0.0, end=1.2, text=" Wooden toy.")])
    fake = use_openai("whisper-1", response=resp)
    t = asr.transcribe(WAV_BYTES)
    assert fake.calls[0]["response_format"] == "verbose_json"
    assert fake.calls[0]["timestamp_granularities"] == ["segment"]
    assert [(s.start, s.end, s.text) for s in t.segments] == [(0.0, 1.2, "Wooden toy.")]


def test_openai_failure_surfaces_as_asr_error(use_openai):
    use_openai("", error=openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com")))
    with pytest.raises(asr.ASRError, match="openai"):
        asr.transcribe(WAV_BYTES)
