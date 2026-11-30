"""run_voice_turn hardening (D · T0MYYY): no agent call on empty, silent, too-short or unintelligible audio;
ASR failures are raised clearly; a TTS failure still returns the text answer."""
from __future__ import annotations

import io
import math
import struct
import wave

import pytest

from voice_commerce import pipeline
from voice_commerce.schemas import Transcript, VoiceTurn
from voice_commerce.voice.asr import ASRError
from voice_commerce.voice.tts import TTSError


def make_wav(seconds: float, amplitude: float, rate: int = 16000) -> bytes:
    """16-bit mono WAV holding a 440 Hz tone at `amplitude` (0..1) of full scale."""
    frames = b"".join(struct.pack("<h", int(amplitude * 32767 * math.sin(2 * math.pi * 440 * i / rate)))
                      for i in range(int(seconds * rate)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(frames)
    return buf.getvalue()


SPEECH = make_wav(1.0, 0.3)


@pytest.fixture
def no_agent(monkeypatch):
    monkeypatch.setattr(pipeline, "run_agent", lambda *a, **k: pytest.fail("agent must not be called"))


@pytest.fixture
def no_asr(monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe", lambda *a, **k: pytest.fail("ASR must not be called"))


@pytest.mark.parametrize("audio", [
    pytest.param(b"", id="empty-bytes"),
    pytest.param(make_wav(1.0, 0.0), id="digital-silence"),
    pytest.param(make_wav(1.0, 0.002), id="near-silence"),
    pytest.param(make_wav(0.1, 0.3), id="too-short"),
])
def test_unusable_audio_gets_a_spoken_please_repeat_without_asr_or_agent(no_agent, no_asr, audio):
    turn = pipeline.run_voice_turn(audio, session_id="s1")
    assert isinstance(turn, VoiceTurn)
    assert turn.transcript.text == ""
    assert turn.result.session_id == "s1" and turn.result.recommendations == []
    assert "repeat" in turn.result.answer_text.lower() or "again" in turn.result.answer_text.lower()
    assert turn.speech is not None and turn.speech.text   # the please-repeat is spoken too


def test_blank_transcript_gets_please_repeat_without_agent(no_agent, monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe",
                        lambda audio: Transcript(text="  ", backend="elevenlabs", model="scribe_v3"))
    turn = pipeline.run_voice_turn(SPEECH, session_id="s2")
    assert turn.result.recommendations == [] and "again" in turn.result.answer_text.lower()
    assert turn.transcript.backend == "elevenlabs"


def test_asr_failure_is_raised_for_the_caller_to_show(no_agent, monkeypatch):
    def broken(audio):
        raise ASRError("ElevenLabs HTTP 503: busy")

    monkeypatch.setattr(pipeline, "transcribe", broken)
    with pytest.raises(ASRError, match="503"):
        pipeline.run_voice_turn(SPEECH, session_id="s3")


def test_tts_failure_still_returns_the_text_answer(monkeypatch):
    def broken(text):
        raise TTSError("ElevenLabs HTTP 429: quota")

    monkeypatch.setattr(pipeline, "synthesize", broken)
    turn = pipeline.run_voice_turn(SPEECH, session_id="s4")
    assert turn.speech is None and turn.result.answer_text and turn.result.session_id == "s4"


def test_speak_false_skips_tts(monkeypatch):
    monkeypatch.setattr(pipeline, "synthesize", lambda text: pytest.fail("TTS must not be called"))
    turn = pipeline.run_voice_turn(SPEECH, session_id="s5", speak=False)
    assert turn.speech is None and turn.result.answer_text


def test_audio_file_path_is_accepted(tmp_path):
    clip = tmp_path / "q.wav"
    clip.write_bytes(SPEECH)
    turn = pipeline.run_voice_turn(clip, session_id="s6")
    assert turn.transcript.text and turn.result.session_id == "s6"


def test_compressed_audio_is_not_judged_silent_and_goes_to_asr():
    turn = pipeline.run_voice_turn(b"ID3\x04\x00" + b"\x00" * 2048, session_id="s7")   # mp3 we cannot decode
    assert turn.transcript.text   # mock ASR answered, so it was not short-circuited


def test_text_turn_runs_agent_and_speaks_with_a_typed_transcript():
    turn = pipeline.run_text_turn("wooden toy under 25", session_id="t1")
    assert turn.transcript.text == "wooden toy under 25" and turn.transcript.backend == "typed"
    assert turn.result.session_id == "t1" and turn.speech is not None and turn.asr_latency_ms == 0


def test_text_turn_tts_failure_still_returns_text(monkeypatch):
    def broken(text):
        raise TTSError("ElevenLabs HTTP 429: quota")

    monkeypatch.setattr(pipeline, "synthesize", broken)
    turn = pipeline.run_text_turn("hi", session_id="t2")
    assert turn.speech is None and turn.result.answer_text


def test_on_stage_reports_each_stage_in_order():
    seen = []
    pipeline.run_voice_turn(SPEECH, session_id="t3", on_stage=seen.append)
    assert seen == ["asr", "agent", "tts"]
    seen.clear()
    pipeline.run_text_turn("hi", session_id="t4", speak=False, on_stage=seen.append)
    assert seen == ["agent"]


def test_on_stage_on_unusable_audio_only_reports_tts():
    seen = []
    pipeline.run_voice_turn(b"", session_id="t5", on_stage=seen.append)
    assert seen == ["tts"]


def test_on_transcript_gets_the_transcript_before_the_agent_runs():
    events = []
    turn = pipeline.run_voice_turn(SPEECH, session_id="t6", on_stage=events.append,
                                   on_transcript=lambda t: events.append(("transcript", t.text)))
    assert events == ["asr", ("transcript", turn.transcript.text), "agent", "tts"]


def test_on_transcript_is_not_called_for_unusable_audio():
    seen = []
    pipeline.run_voice_turn(b"", session_id="t7", on_transcript=seen.append)
    assert seen == []
