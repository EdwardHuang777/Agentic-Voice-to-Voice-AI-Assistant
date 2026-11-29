# Streamlit UI design (member D (T0MYYY))

Date: 2026-11-28. Status: approved by the user (2026-11-28). Code goes in `app/` (owned by D (T0MYYY)); run with `make app`.

## Intent

The app is what users and graders see: the live demo runs on it and it carries the UI/UX rubric (8 pts) and the
visible half of Functionality (25 pts). It must show, per INSTRUCTION.md §6 and `handoff/handoff_D.md` §4.4: mic
recording and upload, the transcript with timestamps, agent execution (step log), a product comparison table,
citations with private doc IDs and live links, TTS playback, and evaluation evidence.

Direction from the user: a ChatGPT-style chat, moving towards OpenAI's **Intelligent UI** (GPT-6, Oct 2026), where
an answer is rendered as visual components when that helps (cards, badges, chips) and as plain text when it
doesn't. The user wants the visualization done well and no extra features beyond what the assignment asks for. We don't need to match it, only move that way.

## Goals

- Chat layout: turns stack top to bottom; the demo's three-turn conversation (recommend → current price → cheapest)
  reads naturally on a projector.
- Each assistant turn picks its presentation from the `AgentResult`:
  - **recommendations present** → a row of product cards, a "compare as table" toggle, citation chips;
  - **input blocked by safety** (`safety` has `stage=="input"` and `action=="block"`) → a shield-style notice, no cards;
  - **anything else** (greeting, clarifying question, out of catalog, nothing matched, agent apology) → plain text.
- Every turn: spoken answer player (autoplay for the newest turn only), transcript with segment timestamps in an expander.
- A right-hand **agent panel** for the newest turn: node timeline with per-node latency, tool calls, safety
  decisions, critic verdict, ASR / agent / TTS latency.
- Two top-level tabs: **Assistant** and **Evaluation**.
- Works offline for development and tests: `AGENT_MOCK=1` (fixture result), `TOOLS_MOCK=1` (real agent, fixture tools),
  `ASR_PROVIDER=mock` / `TTS_PROVIDER=mock`.

## Non-goals

Follow-up suggestion buttons (user's decision: not required, no extra features); streaming tokens or streaming audio; hands-free voice activity detection; login or multi-user; a mobile layout;
editing or buying products; changing C (Leo37257)'s `AgentResult` or any other member's code.

## Anti-goals (a failure even if it runs)

- Showing anything the result doesn't contain: no invented rating, price, image, stock or claim. Missing → say so.
- Showing an API key anywhere (config panel, errors, debug JSON).
- Reading citations, ids or URLs aloud (TTS speaks only `spoken_summary`, already sanitized by `voice/tts.py`).
- Crashing on any valid `AgentResult` shape: 0, 1, 2 or 3 recommendations, `intent=None`, `tool_calls[].result=None`,
  empty citations, missing trace.
- Re-running a turn by accident: Streamlit reruns the script on every click, and `st.audio_input` keeps its value.

## Constraints

- Streamlit 1.67 (locked in `uv.lock`); `st.audio_input`, `st.chat_input`, `st.chat_message`, `st.html` available.
- Backend calls only through D (T0MYYY)'s own code: `pipeline.run_voice_turn` for audio, and a new text-turn helper in
  `pipeline.py` for typed input (see below). Never import another member's internals.
- Browsers allow the mic only on `localhost` or HTTPS; the demo runs from localhost.
- A turn takes about 5–8 s with a hosted model; the UI shows progress while it runs.

## Approaches considered

1. **Native Streamlit components only** (chat messages, bordered containers, columns, native buttons, light CSS).
   Most robust and fully testable with `streamlit.testing.v1.AppTest`, but cards keep the stock Streamlit look.
2. **Native layout and interaction, cards rendered as HTML/CSS via `st.html`** (chosen). Chat flow,
   recording and the side panel are native; product cards, price badges, rating stars and the safety
   notice are our own escaped HTML. Closest to the Intelligent UI look with no frontend toolchain. Cards themselves
   are not clickable, and HTML is tested as generated strings rather than clicked.
3. **Custom React component**: full control and clickable cards, but adds npm and a build step, several times the
   work, and complicates fresh-clone setup for teammates. Rejected.

The user picked **2**.

## Design

### Files

| File | Responsibility |
|---|---|
| `app/streamlit_app.py` | Page config, tabs, sidebar, session state, input handling, chat loop, wiring |
| `app/components/view.py` | Pure functions over `AgentResult` → plain data for rendering (no Streamlit import) |
| `app/components/cards.py` | Pure functions → escaped HTML strings: product card, card row, safety notice, citation chips |
| `app/components/agent_panel.py` | Renders the right-hand agent panel (Streamlit) |
| `app/components/eval_tab.py` | Renders the Evaluation tab (Streamlit) |
| `app/styles.css` | The card / badge / chip styles, injected once |
| `src/voice_commerce/pipeline.py` | Adds `run_text_turn(text, session_id, speak) -> VoiceTurn` for typed input (agent + TTS, same failure rules), documented as an app-only helper, not part of D (T0MYYY)'s interface; and an optional keyword-only `on_stage` callback on both functions (see Input) |

`view.py` and `cards.py` hold all the logic worth testing and never import Streamlit.

### Session state

`st.session_state` holds `session_id` (uuid hex, new per conversation), `turns: list[VoiceTurn]` and `last_audio_digest` (sha256 of the last processed mic
or upload bytes, so the same recording is never processed twice). "New conversation" in the sidebar clears turns and
makes a new `session_id`.

### Input

At the bottom of the chat column: `st.audio_input` (mic), a compact `st.file_uploader` (wav/mp3/m4a/webm/ogg/flac),
and `st.chat_input` for text. New audio → `run_voice_turn`; text → `run_text_turn`. While a turn
runs, an `st.status` box shows "Transcribing… / Thinking… / Speaking…", driven by an optional keyword-only
`on_stage: Callable[[str], None] | None = None` argument that the pipeline calls with "asr", "agent", "tts" before each
stage (my call: backward compatible, the default keeps today's behaviour, E (lucylyx03)'s scripts and
`tests/test_interfaces.py` are unaffected; mentioned in the PR).

### Evidence lookup across the session

Images, rating counts and evidence snippets come from `ProductHit`s, which only appear in `rag.search` tool-call
results. Follow-up turns (the demo's "current price" and "cheapest") often skip `rag.search` because the agent answers
from memory. So `view.py` builds a session evidence index: every `ProductHit` from the `rag.search` results of all
turns in this session, keyed by `doc_id`, the newest one winning. A card uses the index entry for its `doc_id`
(my call: this is evidence that really was retrieved in this conversation, not invented; nothing is taken from
outside the session). Without an entry the card shows the placeholder image and no rating count.

### Assistant turn rendering

- **User bubble**: the transcript text (typed or ASR). For voice turns an expander "Transcript · 4.2 s · scribe_v3"
  lists segments as `[0.06–4.14] text`.
- **Answer text**: `answer_text` as markdown, with citation tokens (`[amz-…]`, `[W1]`) turned into small chips.
- **Spoken answer**: `st.audio(speech.path)`, autoplay only for the newest turn; "voice unavailable" caption when
  `speech is None` and speaking is on.
- **Product cards** (recommendations present), one per recommendation, in rank order:
  - image: the `image_url` of the matching `ProductHit` (same `doc_id`) in the `rag.search` tool-call results; first URL
    if several are joined with `|`; a neutral placeholder when absent (the sample fixture has `result=None`);
  - title (2 lines max), brand;
  - price badge: `price` with a label from `price_source` ("2020 catalog" / "live" / "live · was $19.99"); when
    `conflict_note` is set the badge turns amber and the note shows under it;
  - rating: `rating` with `rating_count` from the matching `ProductHit` ("★ 4.6 · 1,234 ratings"); "No rating" when
    `rating` is None, never 0 stars;
  - chips: materials, age range, availability (in stock / out of stock / limited / unknown);
  - unit price when present (per oz / per piece);
  - `why` in one line; citation chips for `citations`; a "live listing" link when `live_url` is set.
- **Compare as table**: a toggle under the cards shows `st.dataframe` with column_config: image, product, price,
  price source, unit price, rating, materials, age, availability, source (Private / Private + Live), citations.
- **Sources** expander: private citations show doc id, title and the evidence snippet (`features_snippet` of the
  matching `ProductHit`); web citations show a clickable URL and its domain; reconciliation conflicts are highlighted.
- **Safety notice**: shield icon, category and the safe reply text; no cards.

### Agent panel (right column, newest turn)

Node timeline from `trace` (node, latency, summary) with the slowest node marked; tool calls table (tool, args,
latency, cached, result count, ok/error); safety decisions as allow / caution / block badges; critic verdict and
notes; latency strip ASR / agent / TTS; intent and plan JSON in expanders; with "show debug" on, the raw result JSON.

### Sidebar

New conversation; toggles "Speak answers" (default on) and "Show debug" (default off); active configuration read
from `settings` (LLM model, embeddings, web provider, ASR provider + model, TTS provider + model + voice), never keys;
a line telling whether `AGENT_MOCK` / `TOOLS_MOCK` is on.

### Evaluation tab

Loads `eval/results/summary.json` (`EvalSummary`); if missing, loads `tests/fixtures/sample_eval_summary.json`
with a "sample data" banner. Only the latest summary is shown (user's decision: no results exist yet; a v1 → v2 comparison is added later,
once E (lucylyx03) has produced both rounds). Shows metrics as metric cards grouped by source, pass rates by category and by stage as
bar charts, the failure cases table (case, stage, summary, fixed in, link to the run log), and links to the reports.

### Errors

`ASRError` → an error message in the chat ("Couldn't transcribe: … Type your question instead") and the session goes
on. TTS failure → text only. The agent never raises (C (Leo37257)'s contract); its apology renders as plain text.
Any unexpected exception in rendering one turn shows a compact error for that turn instead of breaking the page.

### Look

Light theme with one accent colour, via a new repo-root `.streamlit/config.toml` `[theme]` section (approved by the
user, although it is outside D (T0MYYY)'s listed paths; it only affects the app's look). CSS in `app/styles.css` covers
only our own HTML (cards, badges, chips, safety notice). Rounded cards with a soft border and shadow, consistent
spacing, system font.

## Testing

- `tests/test_voice_ui_view.py`: `view.py` and `cards.py` on the sample fixture and edge shapes (blocked, 0/1 recs,
  `tool_calls[].result=None`, conflict, missing rating, HTML escaping of titles).
- `tests/test_voice_ui_app.py`: `AppTest` runs the app with `AGENT_MOCK=1` + mock ASR/TTS: page loads, a typed
  question renders a turn with recommendations, a second typed question adds a second turn, the Evaluation tab falls back
  to the sample with the banner.
- `tests/test_voice_pipeline.py`: `run_text_turn` cases and the `on_stage` callback order.
- `view.py`: the session evidence index (a follow-up turn without `rag.search` still gets the earlier turn's image).

## Left to the builder

Exact CSS, colours and spacing; icons; component function signatures; how the status box is worded; the
placeholder image.

## Layout revision (2026-11-28, approved by the user after seeing the first version)

ChatGPT / Claude conventions: one composer pinned to the bottom centre (`st.chat_input` with `accept_audio=True` for
the 🎙 button and `accept_file=True` for attaching a clip; ✕ cancels a recording, ✓ sends it), a centred
conversation, "Agent steps" as a collapsible block at the top of each answer (open for the newest turn) instead of a
right-hand panel, and Evaluation as a separate page in the sidebar navigation instead of a tab. The separate
`st.audio_input` and `st.file_uploader` widgets are gone; because `st.chat_input` hands over each submission once,
the audio dedupe (`should_process_audio`) is no longer needed. A submission is kept in `state["pending"]` until it
is stored as a turn, so a click during the 5–8 s wait cannot lose it. Not done (user's decision): live transcript
preview while speaking, and editing the transcript before sending.

Theme (2026-11-28, user's request): follows the system light/dark setting (`[theme.light]` / `[theme.dark]` in
`.streamlit/config.toml`, CSS colours as variables switched by `prefers-color-scheme`).
