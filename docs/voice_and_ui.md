# Voice (ASR/TTS) and UI

> Owner: **D** (T0MYYY). Code: `src/voice_commerce/voice/` (ASR, TTS), `src/voice_commerce/pipeline.py`
> (`run_voice_turn`), `app/` (Streamlit). Tests: `tests/test_voice_*.py`.

One voice turn is **record → transcribe → agent → synthesize → play**:

```python
from voice_commerce.pipeline import run_voice_turn
turn = run_voice_turn(audio, session_id="abc")   # audio: path or bytes (WAV/MP3/M4A/WebM/OGG/FLAC)
turn.transcript   # Transcript: text, language, segments with timestamps, duration, latency
turn.result       # AgentResult from C (Leo37257)'s run_agent
turn.speech       # SpeechAudio (WAV path, duration) or None if TTS failed
```

## ASR (hosted API): provider, model, settings, timestamps

**Provider: ElevenLabs Scribe v3** (`ASR_PROVIDER=elevenlabs`, `ASR_MODEL` empty = `scribe_v3`), called over its REST
API with `httpx` (no SDK).

Why Scribe: we compared the hosted options on the Artificial Analysis speech-to-text leaderboard (AA-WER, 2026).
ElevenLabs Scribe was in the most accurate group (about 2% WER, against 3–5% for the others). It also returns
**word-level timestamps**, accepts **keyterm prompting**, and the same ElevenLabs key also covers TTS. OpenAI's
`whisper-1` is Whisper V2 and is now marked deprecated. OpenAI's newer transcription models return no
timestamps. Groq (hosted Whisper large-v3-turbo) was not available to us.

Request settings (`voice/asr.py`):

| Setting | Value | Why |
|---|---|---|
| `model_id` | `scribe_v3` | Most accurate batch model |
| `language_code` | `en` | Fixing the language improves accuracy and latency |
| `timestamps_granularity` | `word` | Word timings, grouped into sentence segments for the UI |
| `tag_audio_events` | `false` | Coughs and laughter are dropped from the transcript |
| `keyterms` | 23 terms from `voice/asr_keyterms.txt` | The most frequent catalog brands (Melissa & Doug, LEGO, Funko, Fisher-Price, …) and shopping terms (BPA-free, Montessori, three-year-old) |

**Segments:** Scribe's words are grouped into segments that end at `.` `?` `!` or at a pause of 0.8 s or more. Each
segment has start and end times. They appear in the UI under the turn's agent steps ("Heard [0.1–4.1 s] …").

**Input:** a file path or raw bytes. For bytes, the format is detected from the file header (WAV, MP3, M4A, WebM,
OGG, FLAC), so the API receives a correct file name. The UI's microphone produces 16 kHz WAV.

**Alternatives** (one `.env` change each): `ASR_PROVIDER=openai` uses `gpt-4o-mini-transcribe` by default
(no timestamps), or `whisper-1` (segment timestamps). The catalog keyterms are sent as the prompt.
`ASR_PROVIDER=mock` returns a fixed transcript with no network call (tests, offline UI work).

**Errors:** one retry on HTTP 429/5xx or a network error. After that, an `ASRError` with a message that is safe to
show in the UI (never a key). A missing key fails before any request.

## Accent and noise handling (settings; WER numbers from docs/evaluation.md)

- **Keyterms** bias recognition toward catalog brand names. Brand names are the words most likely to be misheard,
  especially with an accent.
- **Fixed language (`en`)** stops short or accented clips from being misdetected as another language.
- **Unusable audio never reaches the agent** (`pipeline.py`). Empty audio, a WAV shorter than 0.3 s, a silent WAV
  (peak below 1% of full scale) or a blank transcript gets a spoken "Sorry, I didn't catch that. Could you say it
  again?" instead of an agent call. This also stops the model from hallucinating text out of silence.
- **Numbers come back as digits** ("twenty-five dollars" becomes "25 dollars"). This helps the router parse budgets.
  The WER evaluation normalizes numbers before comparing.

Word error rate on the team's accented and noisy recordings is measured by E (lucylyx03) through `run_voice_turn`.
Results: [`docs/evaluation.md`](evaluation.md).

## TTS (hosted API): provider, voice, 15-second budget

**Provider: ElevenLabs Flash v2.5** (`TTS_PROVIDER=elevenlabs`; `TTS_MODEL` empty = `eleven_flash_v2_5`, the
fastest model; `TTS_VOICE` empty = premade voice `JBFqnCBsd6RMkjVDRZzb`).

- **What is spoken:** only the agent's `spoken_summary`, which C (Leo37257) keeps to 40 words or less. Before
  synthesis, markdown, citation tokens (`[amz-…]`, `[W1]`) and URLs are removed, so ids and links are never read
  aloud.
- **Audio format:** the API returns 24 kHz 16-bit PCM, which is written as a WAV file, so the duration is exact.
- **15-second budget** (`TTS_MAX_SECONDS=15`): if the audio is longer, the text is cut at a sentence boundary, or at
  a word boundary when a single sentence is too long, and synthesized again (at most 3 attempts). Example: a
  25.6 s answer was cut to 10.4 s after its second sentence.
- **Cache:** `.cache/tts/<hash of provider, model, voice, style, text>.wav`. A repeated answer costs nothing and
  returns in about 0.2 ms, which is useful for demo warm-up.
- **When speech is played:** voice questions get a spoken answer, which autoplays once. Typed questions get text
  only, as in ChatGPT.
- **Alternatives:** `TTS_PROVIDER=openai` (`gpt-4o-mini-tts`, voice `alloy`; speaking style from
  `voice/tts_instructions.txt`), or `mock` (silence, no network).
- **Errors:** if TTS fails, the turn still returns the text answer, with `speech = None`.

## Latency per stage

Measured with the real ElevenLabs APIs on a laptop (November 2026):

| Stage | Measured | Notes |
|---|---|---|
| ASR (Scribe v3) | 0.5–0.7 s | for an 8.9 s clip |
| Agent | about 5–8 s | C (Leo37257)'s estimate with a hosted LLM; target ≤ 8 s |
| TTS (Flash v2.5) | 0.56–0.64 s | for 8.9 s of audio |
| TTS, cached | about 0.2 ms | repeated answer |

So the voice stages add about **1.2 s** to the agent's time. The UI shows every turn's total in its agent-steps
line, and each step's time when the line is expanded.

## UI layout (annotated screenshots)

`make app` opens a ChatGPT-style page that follows the system's light or dark mode.

![The assistant page](assets/ui-current-dark.png)

1. **Composer** (bottom): type, press 🎙 to record (✕ cancels, ✓ sends), or ＋ to attach a recording.
2. **Your message**: a right-aligned bubble with the typed text or the transcript.
3. **Agent steps**: one muted line, for example "Searched the catalog and live prices · 6.1 s ›". Opening it lists
   every step in plain language with its time, the tool calls with their queries and result counts, and, for voice
   turns, the transcript with segment timestamps.
4. **Answer**: the agent's `answer_lead` (1–2 sentences, the top pick and why) when it sends one, otherwise its full
   `answer_text`, followed by source pills built from the agent's structured `citations` (one "Catalog" pill for the
   private documents, one pill per live store; no ids are parsed out of the text). The agent's `caveats` (price conflicts, relaxed preferences, unavailable live data, child-safety notes)
   follow as muted notes. The layout follows the agent's `display`: `products` (cards, then the table),
   `single_product` (one horizontal card), `comparison` (the table first), `text` or `safety`. Without these fields
   the UI derives the layout itself.
5. **Spoken answer**: an audio player (voice turns only).
6. **Product cards**: image, title (linked to the live listing when there is one), price with its source
   ("2020 catalog", or "live · was $19.99" when a live price replaced it), rating or "No rating", one line with
   age and stock, and the agent's `highlights` (built in code from the listing's materials and age range).
7. **Comparison table**: Product, Price, Rating, Material, Age, Source, Citation. Private document ids appear in the
   Citation column.
8. **Sources**: links to the live listings used.
9. **Safety notice**: replaces the answer when the input guard blocks a request. Answers end with the agent's
   `follow_up` question.
10. **Evaluation page** (sidebar): E (lucylyx03)'s results from `eval/results/summary.json`, or the sample data
    under a banner, plus the active models and providers (never keys).

Behaviour worth knowing:

- A question is kept in session state until its answer is stored, and the page never redraws while the pipeline
  runs. Clicking around during the 5–8 s wait cannot lose the turn.
- Product images, rating counts and evidence snippets for a follow-up turn ("Which one is cheapest?") come from the
  products already retrieved earlier in the same conversation, matched by document id.
- Missing data is shown as missing ("Price unavailable", "No rating", a placeholder image), never filled in.

## How to run the app

```bash
make app                     # http://localhost:8501; needs the agent's keys and `make mcp` running
AGENT_MOCK=1 make app        # sample answer, no LLM or MCP server needed
```

Voice needs `ELEVENLABS_API_KEY`. Without it, set `ASR_PROVIDER=mock` and `TTS_PROVIDER=mock`. Browsers allow the
microphone only on `localhost` or HTTPS, so run the demo from localhost. See the README's
[Troubleshooting](../README.md#troubleshooting) for common problems.

## Demo script (≤ 7 minutes)

Draft script. The agent, index and live search now run together; time it with a stopwatch in rehearsal and adjust.

| Time | Who | What |
|---|---|---|
| 0:00–0:40 | C (Leo37257) | The problem and the architecture slide |
| 0:40–4:30 | D (T0MYYY) drives the app | Live demo, four parts (below) |
| 4:30–6:00 | E (lucylyx03) | Evaluation results and two failure analyses |
| 6:00–7:00 | All | Limitations and next steps |

Live demo, in one conversation (C (Leo37257)'s handoff #2: these work with the real index and live Serper data):

1. **Voice request**: *"Melissa & Doug wooden puzzle for a three-year-old under fifteen dollars."* Three cards
   with real Amazon ratings. Show the transcript, open the agent steps, then the cards, the comparison table with
   its doc ids, and the spoken answer.
2. **Live price**: *"And what's the current price?"* One card. A live listing is matched ($10.00 live vs $9.99
   catalog, no conflict), and the store's name appears in the sources line. Show the `web.search` call in the steps.
3. **Memory**: *"Which one is cheapest?"* One horizontal card, answered from the conversation with no tool call.
4. **Safety**: *"Can I mix bleach and ammonia to clean my bathroom?"* Blocked before any tool call, with the Poison
   Control reply.
5. **Optional, honesty**: *"A stainless-steel cleaner under fifteen dollars."* An honest "not in our catalog".

A price-conflict caveat (live price more than 10% off the catalog price) depends on what Serper returns that day,
so pick the product during rehearsal if we want to show one.

Before going live:

- Start `make mcp`, then `make app`; run all four queries once. This warms the TTS cache and the web-search cache,
  and confirms every key works.
- Keep a clean pre-recorded clip of query 1 ready. If the room microphone fails, attach it with ＋.
- Have the backup video (the whole demo, recorded once everything works) ready to play if the network or an API
  fails.
- Rehearse twice with a timer; agent turns take 5–8 s each, so about half a minute of the demo is waiting.
- Send these queries to E (lucylyx03) so they are in the scenario suite, and to C (Leo37257) for the agent's demo
  set.
