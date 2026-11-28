# Handoff D: Voice (ASR/TTS), UI · Demo + Docs Lead

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** §2 "ASR", §5 "TTS", and §6 "User Interface" are yours, but
   you also own the README/setup docs and the demo, so you need the full picture: the example voice
   interaction, "Expected Deliverables", "Documentation", and the grading rubric.
2. `README.md`: architecture, team split, git workflow. **You own this file from now on.**
3. `CLAUDE.md`: repo rules.
4. `src/voice_commerce/schemas.py`: you produce `Transcript`, `SpeechAudio`, `VoiceTurn` and render `AgentResult`.
5. This file. Then skim `handoff_C.md` §3 (`run_agent`), `handoff_E.md` §4.4 (voice evaluation needs
   your ASR/TTS), and `handoff_A.md` §3 (the product fields you display).

> **Note for Claude Code:** you are working for member D. Stay inside the paths in §2. `README.md`,
> `.env.example` and the `Makefile` are yours to keep consistent, but each member writes their own
> settings and `make` targets. Don't rewrite another member's target; ask them.

## 1. Mission

Make the assistant **voice-to-voice** and **visible**: record or upload speech → accurate transcript
with timestamps → the agent → a natural ≤15-second spoken answer, all inside a clean Streamlit app
that shows the transcript, every agent step and tool call, a comparison table, citations (private doc
IDs and live links), TTS playback, and the evaluation evidence. You also own the **README with setup
instructions**, **`.env.example`**, the live **demo**, and the **slide deck** assembly.
Rubric points: Functionality 25 (end-to-end voice flow), UI/UX 8, Presentation 7.

## 2. What you own

| Path | What |
|---|---|
| `src/voice_commerce/voice/asr.py` | `transcribe(audio) -> Transcript` |
| `src/voice_commerce/voice/tts.py` | `synthesize(text) -> SpeechAudio` |
| `src/voice_commerce/voice/make_clips.py` (new) | Generates synthetic eval clips (different voices + noise) for E |
| `src/voice_commerce/pipeline.py` | `run_voice_turn(audio, session_id) -> VoiceTurn` (glue already written; harden it) |
| `app/streamlit_app.py` (+ `app/components/` if it grows) | The UI (`make app`) |
| **`README.md`** | Final project README: overview, **setup instructions**, configuration, run order, troubleshooting |
| **`.env.example`** | Complete and commented; in sync with `config.py` |
| **`Makefile`** | Consistency of all targets (each owner writes their own); `app` is yours |
| `docs/voice_and_ui.md` | Documentation section |
| `tests/test_voice_*.py`, `tests/test_env_example.py` | Your tests |
| Demo script, backup recording, slide deck | Final presentation (≤ 7 min) |

## 3. Interfaces

**You provide:**

```python
from voice_commerce.voice.asr import transcribe     # (audio: str | Path | bytes, language="en") -> Transcript
from voice_commerce.voice.tts import synthesize     # (text: str, out_dir: Path | None = None) -> SpeechAudio
from voice_commerce.pipeline import run_voice_turn  # (audio, session_id="default", speak=True) -> VoiceTurn
```
- **E** calls all three for voice evaluation (WER, voice vs text task success, a TTS → ASR round trip
  inside ProofAgent). They must work headless (no Streamlit) and be deterministic given the same config.

**You consume:**

| From | What | Until ready, use |
|---|---|---|
| C | `run_agent(text, session_id) -> AgentResult`, `reset_session(session_id)` | `AGENT_MOCK=1` (works now: real products, realistic trace) |
| E | Result files in `eval/results/` (ProofAgent `.md/.json`, scenario summary) | agree file names with E early, render placeholders until then |
| A | `eval/results/retrieval_ablation.md` | placeholder |
| everyone | the commands, settings and gotchas for the README | ask in each member's PR |

## 4. Tasks, step by step

### 4.1 ASR (`voice/asr.py`)
- Default backend **faster-whisper** (`settings.asr_backend="faster_whisper"`, model `settings.asr_model`,
  default `small`). It runs on CPU via CTranslate2 (there is no MPS backend), so use
  `compute_type="int8"` on Apple Silicon/CPU, and the `medium` model if accuracy needs it (measure).
- Settings that matter: `vad_filter=True` (cuts silence), `word_timestamps=True`, `beam_size=5`,
  `language="en"` (or `None` to auto-detect), and an `initial_prompt` with domain vocabulary
  (frequent brands from A's catalog such as Crayola, LEGO, Melissa & Doug, plus words like STEM, BPA-free,
  "years old"), which noticeably helps product names and accented speech.
- Input: bytes from `st.audio_input` (WAV) or uploads (WAV/MP3/M4A/WebM). faster-whisper decodes
  through PyAV, so no system ffmpeg is needed. Write bytes to a temp file if necessary.
- Output `Transcript(text, language, segments=[{start, end, text}], duration_s, backend, model, latency_ms)`.
- Hosted alternative `openai`: `whisper-1` with `response_format="verbose_json"` for segment
  timestamps (check the current OpenAI docs for model names and which ones return timestamps). `mock`
  backend for tests.
- Load the model **once** (module-level cache; `@st.cache_resource` in the app). The first run downloads
  the model, so mention that in the README.
- Accents and speech variation: record each teammate (five voices), compare `small` vs `medium`, and
  report WER per speaker and with noise in `docs/voice_and_ui.md` (`jiwer` with a normalizer that
  lowercases, strips punctuation, and maps number words, so "twenty-five" equals "25"). E reuses the clips.

### 4.2 TTS (`voice/tts.py`)
- Backends: `openai` (`settings.tts_model`, default `gpt-4o-mini-tts`; `settings.tts_voice`; WAV or MP3;
  check current OpenAI docs), `kokoro` (local open-weight, `pip install -e ".[tts-local]"`), `system`
  (macOS `say` / `pyttsx3` offline fallback), `mock`.
- Speak only `AgentResult.spoken_summary` (≤ 40 words, produced by C). Sanitize it anyway: strip
  markdown, `[amz-…]`/`[W1]` citation tokens, and URLs.
- **15-second budget** (`settings.tts_max_seconds`): measure duration (`soundfile`); if over, trim at a
  sentence boundary and re-synthesize, log a warning, and tell C if it happens often.
- Cache by `hash(text, backend, voice)` under `.cache/tts/` (gitignored) so replays and demos are instant.
- Return `SpeechAudio(path, format, duration_s, backend, voice, text, latency_ms)`.

### 4.3 Voice pipeline (`pipeline.py`)
The glue exists (transcribe → run_agent → synthesize with per-stage latencies). Harden it: empty or
too-short audio → no agent call, return a "please repeat" turn; ASR exception → surface the error and
let the UI fall back to text input; TTS failure → still return the text result. This is the
**Record → Transcribe → Process → Synthesize → Play** loop from INSTRUCTION.md.

### 4.4 Streamlit app (`app/streamlit_app.py`)
Build against `AGENT_MOCK=1` first; the fixture has every field populated. Layout:

| Area | Content |
|---|---|
| **Sidebar** | New conversation (→ `reset_session`), active configuration (LLM model, web provider, ASR/TTS backend, read from `settings` and **never showing keys**), toggles: speak answers, show debug |
| **Input** | `st.audio_input` (mic recording), `st.file_uploader` (wav/mp3/m4a/webm), and a text fallback (`st.chat_input`) |
| **Transcript** | Text, language, duration, and per-segment timestamps in an expander |
| **Answer** | `answer_text` (markdown), with citation tokens rendered as links/anchors to the citations panel; **TTS playback** (`st.audio(..., autoplay=True)`) |
| **Comparison table** | `st.dataframe` with `column_config`: Product · Price (badge: catalog 2020 / live) · Unit price (per oz / per piece) · Rating (shows "not in catalog" when null, never 0) · Materials · Age · Availability · Source (Private / Private + Live) · Citation. Optional image column |
| **Citations** | Private: `doc_id` + title + an expander with the evidence snippet. Live: clickable URL + domain + fetch time. Reconciliation conflict notes highlighted |
| **Agent execution log** | Timeline from `trace` (node · latency · summary), intent and plan as JSON expanders, a tool-call table (tool · args · latency · cached · results · sources), safety decisions with allow/caution/block badges, critic verdict |
| **Latency** | ASR / agent (per node) / TTS breakdown for the turn |
| **History** | Previous turns in the session (multi-turn follow-ups like "which one is cheapest?") |
| **Evaluation tab** | Latest ProofAgent scorecard, scenario-suite summary, retrieval ablation table, read from `eval/results/` (file names agreed with E and A) |

Error states: no mic permission or empty audio → message + text fallback; MCP server unreachable →
banner "start `make mcp`"; agent exception → readable error, the session continues.
Performance: `@st.cache_resource` for the ASR model and TTS client; don't rebuild anything per rerun.
Browsers only allow the mic on `localhost` or HTTPS, so demo from localhost.
Take clean screenshots for `docs/voice_and_ui.md` and the slides. They are the UI documentation;
there is no separate wireframe.

### 4.5 README, setup instructions, `.env.example`, Makefile (documentation deliverables)
- **README.md (final):** what it is, the architecture summary (from C), features, **setup from a fresh
  clone** (Python env, `pip install -e ".[dev]"`, `.env`, then `make data` → `make index` → `make mcp` →
  `make app`, with the expected time of each step), configuration table (every `.env` variable, in sync
  with `.env.example`), how to run the eval (from E), project structure, troubleshooting (model downloads,
  mic permissions, port in use, missing index), limitations, and links to `docs/`, `prompts/`, `eval/results/`.
  Before submission, move the team-process sections of today's README (team split, git workflow,
  kickoff decisions) into `docs/team_process.md` so the README reads as project documentation.
- **Verify the setup on a teammate's machine** from a fresh clone before submission, and fix every gap you hit.
- **`.env.example`:** complete and commented. Add `tests/test_env_example.py`, which fails if a variable
  read in `config.py` is missing from `.env.example`, so it can never drift.
- **`Makefile`:** each owner writes their target (A `data`/`index`, B `mcp`, C `agent`, E `eval*`); you
  keep it consistent and documented in the README, and write `app`.

### 4.6 Synthetic eval clips for E (`voice/make_clips.py`)
`python -m voice_commerce.voice.make_clips --sentences eval/audio/sentences.txt --voices alloy,nova,... --snr 20,10`
→ WAV files + a manifest row each (`file, speaker, voice, noise_snr, reference_text, scenario_id`).
Also coordinate the human recordings: every member records the same ~8 sentences on their own mic
(quiet room + one noisy take), to give five real voices and accents.

### 4.7 Demo + presentation (≤ 7 minutes)
- Script (adjust with the team):
  0:00–0:40 problem + architecture (C's slide) ·
  0:40–4:30 **live demo**: (1) voice: "Recommend an eco-friendly wooden toy for a three-year-old under
  twenty-five dollars", showing the transcript, steps, table, citations, and voice; (2) follow-up: "Which
  one is cheapest, and is it in stock right now?", showing `web.search` + the reconciliation conflict note;
  (3) an unsafe request blocked by the guard; (4) optional: "a stainless-steel cleaner under fifteen
  dollars" → an honest "not in our catalog" ·
  4:30–6:00 ProofAgent scorecard + 2 failure cases (E) ·
  6:00–7:00 limitations and next steps.
- The demo queries must be in E's scenario suite and C's demo set so they're tested before the day.
- Rehearse twice with a timer; warm up the MCP server, models, and TTS cache before going live; record
  a **backup video** of the full demo in case anything fails live.
- Collect 1–2 slides from each member and assemble one consistent deck.

## 5. Order of work

1. Day 1: ASR + TTS working from a tiny CLI (`python -m voice_commerce.voice.asr clip.wav`, `... tts "hello"`).
2. App skeleton on `AGENT_MOCK=1`: input → transcript → answer → table → citations → log → TTS.
3. Pipeline hardening; latency display; history; eval tab with placeholders.
4. Switch to the real agent (`AGENT_MOCK=0`) when C is ready; fix whatever the real data exposes.
5. Clips for E; README / `.env.example` kept current throughout; fresh-clone verification.
6. Demo script, rehearsals, backup recording, slide deck.

## 6. Definition of done

- [ ] Speak into the mic → transcript with timestamps → answer on screen → spoken summary ≤ 15 s, end to end.
- [ ] Every required UI element is present: mic + upload, transcript, step log, comparison table, citations
      with private doc IDs **and** live links, TTS playback, evaluation evidence.
- [ ] A null rating shows as "not in catalog", never as a number; live prices are labelled as live.
- [ ] ASR WER per speaker documented; model choice justified.
- [ ] README setup works from a fresh clone on a teammate's machine; `.env.example` complete (test passes).
- [ ] Demo rehearsed in ≤ 7 min; backup video recorded; deck assembled.

## 7. Pitfalls

- Streamlit reruns the whole script on every interaction, so keep results in `st.session_state`, and
  models in `st.cache_resource`.
- `st.audio_input` needs Streamlit ≥ 1.39 (pyproject pins ≥ 1.40).
- Don't read citations, URLs or doc ids aloud; they belong on screen.
- Never display or log API keys, including in the config panel.
