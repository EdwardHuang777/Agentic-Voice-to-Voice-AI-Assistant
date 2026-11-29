"""Test-wide defaults: logs go to a temp dir (never the repo's logs/), tools run on fixtures."""
import os
import tempfile

os.environ.setdefault("LOG_DIR", tempfile.mkdtemp(prefix="vc-test-logs-"))
os.environ.setdefault("TOOLS_MOCK", "1")
os.environ.setdefault("ASR_PROVIDER", "mock")  # D: no hosted ASR/TTS calls in tests
os.environ.setdefault("TTS_PROVIDER", "mock")

import pytest


@pytest.fixture(autouse=True)
def _offline_llm(monkeypatch):
    """`make test` never calls a hosted LLM (no keys needed, no cost, no flakiness): every node then takes its
    deterministic fallback. Tests that need scripted model behaviour override this with their own fakes."""
    from voice_commerce.llm import provider

    def unavailable(*args, **kwargs):
        raise RuntimeError("LLM disabled in tests")

    monkeypatch.setattr(provider, "structured", unavailable)
    monkeypatch.setattr(provider, "get_chat_model", unavailable)
