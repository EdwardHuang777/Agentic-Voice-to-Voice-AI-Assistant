"""Minimal ElevenLabs REST client shared by asr.py and tts.py (D-internal). Plain httpx, no SDK.

post(path, **httpx_kwargs) -> httpx.Response   # raises ElevenLabsError; retries once on 429/5xx/network errors
"""
from __future__ import annotations

import httpx

from voice_commerce.config import settings

BASE_URL = "https://api.elevenlabs.io"
_TIMEOUT_S = 30.0
_RETRYABLE = {429, 500, 502, 503, 504}
_transport: httpx.BaseTransport | None = None  # tests swap in httpx.MockTransport


class ElevenLabsError(RuntimeError):
    """Message is safe for the UI: status + the API's error detail, never the key."""


def post(path: str, **kwargs) -> httpx.Response:
    if not settings.elevenlabs_api_key:
        raise ElevenLabsError("ElevenLabs needs ELEVENLABS_API_KEY in .env")
    with httpx.Client(base_url=BASE_URL, timeout=_TIMEOUT_S, transport=_transport,
                      headers={"xi-api-key": settings.elevenlabs_api_key}) as client:
        for attempt in (1, 2):
            try:
                resp = client.post(path, **kwargs)
            except httpx.TransportError as e:
                if attempt == 2:
                    raise ElevenLabsError(f"ElevenLabs unreachable: {e.__class__.__name__}") from e
                continue
            if resp.status_code < 400:
                return resp
            if resp.status_code in _RETRYABLE and attempt == 1:
                continue
            break
    detail = resp.text[:200]
    if resp.status_code == 401:
        raise ElevenLabsError(f"ElevenLabs rejected the key (401): check ELEVENLABS_API_KEY and its permissions. {detail}")
    raise ElevenLabsError(f"ElevenLabs HTTP {resp.status_code}: {detail}")
