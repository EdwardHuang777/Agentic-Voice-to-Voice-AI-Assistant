# Handoff D (T0MYYY): Voice (ASR/TTS APIs), UI · Docs + Demo Lead

> **Status:** the original work package, kept as written. Part D is done and merged: see `docs/voice_and_ui.md`. The README is the project doc; `docs/team_process.md` was not created, the team process is the second half of `README.md`.

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** §2 "ASR", §5 "TTS", and §6 "User Interface" are yours, but you
   also own the README/setup docs and the demo, so you need the full picture: the example voice interaction,
   "Expected Deliverables", "Documentation", and the grading rubric.
2. `README.md`: the five interfaces (§2), team split, git workflow. **You own this file from now on.**
3. `CLAUDE.md`: repo rules.
4. `src/voice_commerce/schemas.py`: you produce `Transcript`, `SpeechAudio`, `VoiceTurn`; you render `AgentResult` and `EvalSummary`.
5. This file.

> **Note for Claude Code:** you are working for member D (T0MYYY). You consume exactly two things: C (Leo37257)'s
> `run_agent()` and E (lucylyx03)'s `eval/results/summary.json`. Both already exist as fixtures, so you never wait. Stay
> inside the paths in §3. For README / `.env.example` / `Makefile` you keep things consistent, but each member
> writes their own settings and `make` targets.

## 1. Mission

Make the assistant **voice-to-voice** and **visible**: record or upload speech → transcript with timestamps
(hosted ASR API) → the agent → a natural ≤15-second spoken answer (hosted TTS API), inside a clean Streamlit
app that shows the transcript, every agent step and tool call, a comparison table, citations (private doc IDs
and live links), TTS playback, and the evaluation evidence. You also own the **README with setup instructions**,
**`.env.example`**, the live **demo**, the **backup video**, and the **slide deck**.
Rubric points: Functionality 25 (end-to-end voice flow), UI/UX 8, Presentation 7.

## 2. Your ONE interface

```python
from voice_commerce.pipeline import run_voice_turn
turn: VoiceTurn = run_voice_turn(audio, session_id="abc", speak=True)   # audio: path | bytes (WAV/MP3/M4A/WebM)
# turn.transcript (Transcript), turn.result (AgentResult), turn.speech (SpeechAudio | None), per-stage latencies
```
- Plus the Streamlit app itself, for end users.
- **Stub status:** works end to end today: mock ASR (fixed transcript) → `run_agent` stub → mock TTS (0.5 s
  silence WAV). E (lucylyx03) builds voice evaluation on it now. You replace the internals (`voice/asr.py`, `voice/tts.py`);
  the signature stays. It must work headless (no Streamlit) because E (lucylyx03) calls it from scripts.

**You consume:**

| From | What | Today |
|---|---|---|
| C (Leo37257) | `run_agent(text, session_id) -> AgentResult` | stub returns the fixture (real products, a realistic trace) |
| E (lucylyx03) | `eval/results/summary.json` (`EvalSummary`) | `tests/fixtures/sample_eval_summary.json` |

## 3. What you own

| Path | What |
|---|---|
| `src/voice_commerce/voice/asr.py` | `transcribe(audio) -> Transcript` (internal; hosted API) |
| `src/voice_commerce/voice/tts.py` | `synthesize(text) -> SpeechAudio` (internal; hosted API) |
| `src/voice_commerce/pipeline.py` | `run_voice_turn()`, your interface |
| `app/streamlit_app.py` (+ `app/components/`) | The UI (`make app`) |
| **`README.md`** | Final project README: overview, **setup instructions**, configuration, run order, troubleshooting |
| **`.env.example`** | Complete, commented, in sync with `config.py` |
| **`Makefile`** | Consistency of all targets (each owner writes theirs); `app` is yours |
| `docs/voice_and_ui.md` | Documentation section |
| `tests/test_voice_*.py`, `tests/test_env_example.py` | Your tests (`test_interfaces.py::test_D_*` must keep passing) |
| Slides, demo script, backup video | Final presentation (≤ 7 min) |
| your section of `config.py` | `ASR_*`, `TTS_*` |

## 4. Tasks, step by step

### 4.1 ASR via API (`voice/asr.py`)
- Default `settings.asr_provider="openai"`, `settings.asr_model="whisper-1"` with `response_format="verbose_json"`
  (and segment timestamps) → `Transcript(text, language, segments=[{start, end, text}], duration_s, backend, model, latency_ms)`.
  Check the current OpenAI docs for model names and which models return timestamps (a newer transcription model
  may be more accurate but may not return segments; if you switch, keep segments working or document the trade-off).
- Accuracy levers: `language="en"`, and a `prompt` with domain vocabulary (frequent brands: Crayola, LEGO, Melissa
  & Doug; terms like STEM, BPA-free, "years old"), which helps product names and accented speech.
- Accept bytes from `st.audio_input` (WAV) and uploads (WAV/MP3/M4A/WebM); pass a filename with the right
  extension to the API. Retry once on transient errors; clear errors otherwise. Keep a `mock` provider for tests.
- E (lucylyx03) measures WER on the team's recordings through your interface; read E (lucylyx03)'s numbers and tune the vocabulary prompt.

### 4.2 TTS via API (`voice/tts.py`)
- Default `openai` (`settings.tts_model="gpt-4o-mini-tts"`, `settings.tts_voice`); optional `elevenlabs`
  (`ELEVENLABS_API_KEY`); `mock`. Check current provider docs for model and voice names.
- Speak only `AgentResult.spoken_summary` (C · Leo37257 keeps it ≤ 40 words). Sanitize anyway: strip markdown, citation tokens
  (`[amz-…]`, `[W1]`), and URLs.
- **15-second budget** (`settings.tts_max_seconds`): measure the duration (`soundfile`); if over, trim at a sentence
  boundary and re-synthesize, and log it.
- Cache by `hash(text, provider, voice)` under `.cache/tts/` (gitignored): replays and demos are instant and cost nothing.

### 4.3 Voice pipeline (`pipeline.py`)
Glue exists (transcribe → run_agent → synthesize, with per-stage latency). Harden it: empty/too-short audio → no
agent call, return a "please repeat" turn; ASR failure → a clear error (the UI falls back to text); TTS failure →
still return the text result (`speech=None`). This is **Record → Transcribe → Process → Synthesize → Play**.

### 4.4 Streamlit app (`app/streamlit_app.py`)
Build it against the stubs right away; the fixture has every field populated.

| Area | Content |
|---|---|
| **Sidebar** | New conversation (= new `session_id`), active configuration (LLM, embeddings, web provider, ASR/TTS models from `settings`; **never keys**), toggles: speak answers, show debug |
| **Input** | `st.audio_input` (mic), `st.file_uploader` (wav/mp3/m4a/webm), text fallback (`st.chat_input`) |
| **Transcript** | Text, language, duration, per-segment timestamps (expander) |
| **Answer** | `answer_text` as markdown, with citation tokens rendered as anchors/links to the citations panel; **TTS playback** (`st.audio(..., autoplay=True)`) |
| **Comparison table** | `st.dataframe` + `column_config`: Product · Price (badge: catalog 2020 / live) · Unit price (per oz / per piece) · Rating ("not in catalog" when null, never 0) · Materials · Age · Availability · Source (Private / Private + Live) · Citation. Optional image column |
| **Citations** | Private: `doc_id` + title + expander with the evidence snippet. Live: clickable URL + domain + fetch time. Reconciliation conflict notes highlighted |
| **Agent execution log** | Timeline from `trace` (node · latency · summary); intent and plan JSON expanders; tool-call table (tool · args · latency · cached · results · sources); safety decisions with allow/caution/block badges; critic verdict |
| **Latency** | ASR / agent (per node) / TTS for the turn |
| **History** | Previous turns of the session (follow-ups like "which one is cheapest?") |
| **Evaluation tab** | Renders `eval/results/summary.json` (`EvalSummary`: metrics, pass rates by category/stage, failure cases with links to reports); fall back to the fixture with a "sample data" banner until E (lucylyx03) publishes |

Error states: no mic permission or empty audio → message + text fallback; MCP server or agent error → readable
banner ("start `make mcp`"), the session continues. Use `st.session_state` for results and `st.cache_resource` for
API clients. Browsers allow the mic only on `localhost`/HTTPS, so demo from localhost. Clean screenshots go into
`docs/voice_and_ui.md` and the slides; they are the UI documentation, so no separate wireframe.

### 4.5 README, setup instructions, `.env.example`, Makefile (documentation deliverables)
- **README.md (final):** what it is, architecture summary (C · Leo37257 sends you one), features, **setup from a fresh clone**
  (Python env, `pip install -e ".[dev]"`, `.env` with which API keys are needed for what, then `make data` →
  `make index` → `make mcp` → `make app`, with the times A (wwang0731) and B (EdwardHuang777) give you), configuration table (every `.env`
  variable), how to run the evaluation (E (lucylyx03)'s commands), project structure, troubleshooting (API key missing, mic
  permissions, port in use, missing index), limitations, links to `docs/`, `prompts/`, `eval/results/`. Before
  submission, move today's team-process sections (team split, git workflow, kickoff decisions) into
  `docs/team_process.md` so the README reads as project documentation.
- **Verify the setup on a teammate's machine** from a fresh clone before submission; fix every gap.
- **`.env.example`:** complete and commented. Add `tests/test_env_example.py`, which fails if a variable read in
  `config.py` is missing from `.env.example`, so it can never drift.
- **`Makefile`:** each owner writes their target; you keep it consistent and documented, and write `app`.

### 4.6 Demo + presentation (≤ 7 minutes)
- Script (adjust with the team): 0:00–0:40 problem + architecture (C (Leo37257)'s slide) · 0:40–4:30 **live demo**: (1) voice:
  "Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars", showing the transcript,
  steps, table, citations, and voice; (2) follow-up "Which one is cheapest, and is it in stock right now?", showing
  `web.search` + the conflict note; (3) an unsafe request blocked; (4) optional: "a stainless-steel cleaner under
  fifteen dollars" → an honest "not in our catalog" · 4:30–6:00 evaluation results + 2 failure cases (E · lucylyx03 presents) ·
  6:00–7:00 limitations and next steps.
- Tell E (lucylyx03) the demo queries so they are in E (lucylyx03)'s scenario suite; tell C (Leo37257) so they are in C (Leo37257)'s demo set.
- Rehearse twice with a timer; warm up the MCP server and the TTS cache before going live; record a **backup video**
  of the whole demo.
- Collect 1–2 slides from each member and assemble one consistent deck.

## 5. Order of work

1. Day 1: ASR + TTS adapters working from a tiny CLI (`python -m voice_commerce.voice.asr clip.wav`, `… tts "hello"`).
2. App on the stubs: input → transcript → answer → table → citations → log → TTS → eval tab (fixture).
3. Pipeline hardening, latency, history, error states.
4. README / `.env.example` / Makefile kept current throughout; fresh-clone verification.
5. Demo script, rehearsals, backup video, deck.

## 6. Definition of done

- [ ] Speak into the mic → transcript with timestamps → answer on screen → spoken summary ≤ 15 s, end to end, all via APIs.
- [ ] Every required UI element: mic + upload, transcript, step log, comparison table, citations with private doc IDs **and** live links, TTS playback, evaluation evidence.
- [ ] A null rating shows "not in catalog"; live prices are labelled as live.
- [ ] README setup works from a fresh clone on a teammate's machine; `.env.example` complete (test passes).
- [ ] Demo rehearsed in ≤ 7 min; backup video recorded; deck assembled; `test_interfaces.py` passes.

## 7. Pitfalls

- Streamlit reruns the whole script on every interaction: keep results in `st.session_state`.
- Don't read citations, URLs, or doc ids aloud; they belong on screen.
- Never display or log API keys, including in the configuration panel.
