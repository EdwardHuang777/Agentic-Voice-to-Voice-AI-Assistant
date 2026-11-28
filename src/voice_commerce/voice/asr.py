"""Speech-to-text. Owner: D.

transcribe(audio: str | Path | bytes, language: str | None = "en") -> Transcript

Backends (settings.asr_backend): 'faster_whisper' (default, local, segment + word timestamps,
VAD filter), 'openai' (hosted; use whisper-1 with verbose_json when timestamps are needed),
'mock'. Accepts WAV/MP3/WebM (Streamlit's st.audio_input gives WAV). Load the model once.
"""
