"""Text-to-speech. Owner: D.

synthesize(text: str, out_dir: Path | None = None) -> SpeechAudio

Backends (settings.tts_backend): 'openai' (gpt-4o-mini-tts), 'kokoro' (local open-weight),
'system' (macOS `say` / pyttsx3 fallback), 'mock'. Enforce settings.tts_max_seconds (~15 s):
measure the duration and trim at a sentence boundary if needed. Cache by hash(text, voice).
"""
