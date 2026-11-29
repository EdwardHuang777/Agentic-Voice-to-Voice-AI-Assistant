"""TTS adapter (D). The mock backend synthesizes silence whose length follows the word count
(0.4 s/word), so the 15-second budget and the cache are exercised offline with real WAV files."""
from __future__ import annotations

import dataclasses
import wave
from types import SimpleNamespace

import pytest

from voice_commerce.config import settings
from voice_commerce.voice import tts


def wav_seconds(path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


@pytest.fixture
def cfg(monkeypatch):
    def _cfg(**overrides):
        monkeypatch.setattr(tts, "settings", dataclasses.replace(settings, **overrides))
    _cfg(tts_provider="mock")
    return _cfg


def test_sanitize_removes_what_should_not_be_read_aloud():
    raw = ("**Top pick:** the Melissa & Doug puzzle [amz-e757234fce03], now $18.99 [W1]. "
           "See https://www.amazon.com/dp/B00ABC for details.\n\n1. `Wooden` blocks")
    assert tts.sanitize_for_speech(raw) == (
        "Top pick: the Melissa & Doug puzzle, now $18.99. See for details. 1. Wooden blocks")


def test_mock_writes_a_wav_whose_measured_duration_is_reported(cfg, tmp_path):
    speech = tts.synthesize("one two three four five six seven eight nine ten", out_dir=tmp_path)
    assert speech.format == "wav" and speech.backend == "mock"
    assert speech.duration_s == pytest.approx(4.0, abs=0.01)
    assert wav_seconds(speech.path) == pytest.approx(4.0, abs=0.01)


def test_over_budget_answer_is_cut_at_a_sentence_boundary(cfg, tmp_path):
    first = "I found three wooden toys under twenty five dollars for your three year old."   # 14 words
    second = "The cheapest is the stacking rainbow at twelve dollars and it is in stock today."  # 15 words
    third = "The others are a puzzle and a shape sorter which both cost a little more than that one."  # 18 words
    speech = tts.synthesize(f"{first} {second} {third}", out_dir=tmp_path)   # 47 words = 18.8 s
    assert speech.text == f"{first} {second}"                                # 29 words = 11.6 s
    assert speech.duration_s <= settings.tts_max_seconds
    assert wav_seconds(speech.path) == pytest.approx(11.6, abs=0.01)


def test_single_overlong_sentence_is_cut_at_a_word_boundary(cfg, tmp_path):
    speech = tts.synthesize(" ".join(["word"] * 50), out_dir=tmp_path)    # 20 s, no sentence break
    assert speech.duration_s <= settings.tts_max_seconds
    assert speech.text.split() == ["word"] * len(speech.text.split()) and len(speech.text.split()) >= 30


def test_repeat_request_is_served_from_cache(cfg, tmp_path, monkeypatch):
    calls = []

    def counting(text, model, voice):
        calls.append(text)
        return b"\x00\x00" * 24000

    monkeypatch.setitem(tts._BACKENDS, "mock", counting)
    a = tts.synthesize("Hello there.", out_dir=tmp_path)
    b = tts.synthesize("Hello there.", out_dir=tmp_path)
    assert len(calls) == 1 and a.path == b.path and b.duration_s == pytest.approx(1.0, abs=0.01)


def test_different_voice_is_not_a_cache_hit(cfg, tmp_path):
    a = tts.synthesize("Hello there.", out_dir=tmp_path)
    cfg(tts_provider="mock", tts_voice="coral")
    b = tts.synthesize("Hello there.", out_dir=tmp_path)
    assert a.path != b.path


class FakeSpeech:
    def __init__(self):
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=b"\x01\x00" * 24000)   # 1.0 s of 24 kHz 16-bit mono PCM


def use_openai(monkeypatch, cfg, model="gpt-4o-mini-tts"):
    cfg(tts_provider="openai", tts_model=model, tts_voice="alloy")
    fake = FakeSpeech()
    monkeypatch.setattr(tts, "_openai_client", lambda: SimpleNamespace(audio=SimpleNamespace(speech=fake)))
    return fake


def test_openai_request_speaks_sanitized_text_as_pcm(monkeypatch, cfg, tmp_path):
    fake = use_openai(monkeypatch, cfg)
    speech = tts.synthesize("Try the puzzle [amz-e757234fce03].", out_dir=tmp_path)
    call = fake.calls[0]
    assert call["model"] == "gpt-4o-mini-tts" and call["voice"] == "alloy"
    assert call["input"] == "Try the puzzle."
    assert call["response_format"] == "pcm"
    assert call["instructions"].strip()
    assert speech.backend == "openai" and speech.voice == "alloy"
    assert wav_seconds(speech.path) == pytest.approx(1.0, abs=0.01)


def test_tts_1_models_get_no_instructions(monkeypatch, cfg, tmp_path):
    fake = use_openai(monkeypatch, cfg, model="tts-1")
    tts.synthesize("Hello.", out_dir=tmp_path)
    assert "instructions" not in fake.calls[0]


def test_backend_failure_surfaces_as_tts_error(monkeypatch, cfg, tmp_path):
    def broken(text, model, voice):
        raise RuntimeError("503 from provider")

    monkeypatch.setitem(tts._BACKENDS, "mock", broken)
    with pytest.raises(tts.TTSError, match="503"):
        tts.synthesize("Hello.", out_dir=tmp_path)


def test_nothing_speakable_is_rejected(cfg, tmp_path):
    with pytest.raises(tts.TTSError, match="nothing to speak"):
        tts.synthesize("[amz-e757234fce03] https://example.com", out_dir=tmp_path)


def test_reported_text_matches_the_audio_even_if_budget_is_never_met(cfg, tmp_path, monkeypatch):
    seen = []

    def always_twenty_seconds(text, model, voice):
        seen.append(text)
        return b"\x00\x00" * (20 * 24000)

    monkeypatch.setitem(tts._BACKENDS, "mock", always_twenty_seconds)
    speech = tts.synthesize("One two three. Four five six. Seven eight nine. Ten eleven twelve.", out_dir=tmp_path)
    assert speech.text == seen[-1]
