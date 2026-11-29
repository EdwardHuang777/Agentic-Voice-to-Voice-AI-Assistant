# Streamlit UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `make app`: a chat-style voice shopping UI that renders each `AgentResult` as product cards, a safety notice, or plain text, with an agent-steps side panel and an Evaluation tab.

**Architecture:** Pure, Streamlit-free modules turn results into view data (`app/components/view.py`) and escaped HTML (`app/components/cards.py`); thin Streamlit modules render them (`agent_panel.py`, `eval_tab.py`, `streamlit_app.py`). Backend calls go through D (T0MYYY)'s `pipeline.py` only.

**Tech Stack:** Python 3.12, Streamlit 1.67 (`st.chat_message`, `st.chat_input`, `st.audio_input`, `st.html`, `streamlit.testing.v1.AppTest`), pydantic models from `voice_commerce.schemas`, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-streamlit-ui-design.md`

## Global Constraints

- Never show what the result doesn't contain: missing price → "Price unavailable", missing rating → "No rating" (never 0 stars), missing image → placeholder.
- Never show an API key (config panel, errors, debug JSON); show only model/provider names from `settings`.
- No follow-up suggestion buttons; no streaming; no changes to other members' code or `schemas.py`.
- All agent/tool text placed in HTML goes through `html.escape`.
- Evidence (image, rating count, snippet) may come from any `rag.search` result in the same session, matched by `doc_id`, newest wins; nothing from outside the session.
- The Evaluation tab shows only the latest summary; falls back to `tests/fixtures/sample_eval_summary.json` with a "sample data" banner.
- Tests run offline: `ASR_PROVIDER=mock`, `TTS_PROVIDER=mock` (already set in `tests/conftest.py`); the agent is replaced with `voice_commerce.mocks.mock_run_agent` in UI tests.

## Review Focus

1. The same recording is still in `st.audio_input` after any later click → it must not create a second turn. Pinned in Task 2 (`should_process_audio`).
2. A product title or brand containing `<`, `>`, `&` or quotes → shown as text, never as markup. Pinned in Task 3.
3. A recommendation with `price=None`, no matching `ProductHit`, or an `image_url` holding several `|`-joined URLs → "Price unavailable", placeholder, first URL. Pinned in Tasks 2 and 3.
4. An agent apology result (`intent=None`, empty `trace`, `tool_calls`, `citations`, `recommendations`) → the turn and the agent panel render without an exception. Pinned in Task 5.
5. `eval/results/summary.json` exists but is not valid `EvalSummary` JSON → sample fallback with the banner plus a warning, not a crash. Pinned in Task 4.

---

### Task 1: Pipeline text turns and stage callback

**Files:**
- Modify: `src/voice_commerce/pipeline.py`
- Test: `tests/test_voice_pipeline.py`

**Interfaces:**
- Produces: `run_text_turn(text: str, session_id: str = "default", speak: bool = True, *, on_stage: Callable[[str], None] | None = None) -> VoiceTurn`; `run_voice_turn(audio, session_id="default", speak=True, *, on_stage=None) -> VoiceTurn` (new keyword-only arg). `on_stage` is called with `"asr"`, `"agent"`, `"tts"` right before each stage that actually runs.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_voice_pipeline.py`)

```python
def test_text_turn_runs_agent_and_speaks_with_a_typed_transcript():
    turn = pipeline.run_text_turn("wooden toy under 25", session_id="t1")
    assert turn.transcript.text == "wooden toy under 25" and turn.transcript.backend == "typed"
    assert turn.result.session_id == "t1" and turn.speech is not None and turn.asr_latency_ms == 0

def test_text_turn_tts_failure_still_returns_text(monkeypatch):
    monkeypatch.setattr(pipeline, "synthesize", lambda t: (_ for _ in ()).throw(TTSError("429")))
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
```

- [ ] **Step 2: Run** `uv run pytest tests/test_voice_pipeline.py -q` → the four new tests FAIL (`run_text_turn` missing / unexpected `on_stage`).
- [ ] **Step 3: Implement** `run_text_turn` and the `on_stage` argument in `pipeline.py`. Transcript for typed input: `Transcript(text=text, backend="typed", model="")`. Reuse `_speak`; call `on_stage("tts")` inside `_speak` only when `speak` is true. Document `run_text_turn` in the module docstring as an app-only helper, not part of D (T0MYYY)'s interface.
- [ ] **Step 4: Run** `uv run pytest -q` → all pass (including `tests/test_interfaces.py::test_D_run_voice_turn`).
- [ ] **Step 5: Commit** `git commit -am "D: run_text_turn and on_stage progress callback in the pipeline"`

---

### Task 2: View model (`app/components/view.py`)

**Files:**
- Create: `app/__init__.py` (empty), `app/components/__init__.py` (empty), `app/components/view.py`
- Test: `tests/test_voice_ui_view.py`

**Interfaces:**
- Consumes: `AgentResult`, `ProductHit`, `SafetyDecision` from `voice_commerce.schemas`.
- Produces (no Streamlit import):
  - `@dataclass(frozen=True) class CardView: rank: int; doc_id: str; title: str; brand: str | None; image_url: str | None; price_text: str; price_label: str; conflict_note: str | None; rating_text: str; chips: list[str]; unit_price_text: str | None; why: str; citations: list[str]; live_url: str | None`
  - `evidence_index(results: list[AgentResult]) -> dict[str, ProductHit]` — every `ProductHit` in `rag.search` tool-call `result["results"]` across the list, later results overwrite earlier ones; skips `result=None`.
  - `card_views(result: AgentResult, index: dict[str, ProductHit]) -> list[CardView]` — in `rank` order.
  - `turn_kind(result: AgentResult) -> Literal["cards", "blocked", "text"]` — `"blocked"` if any `safety` decision has `stage=="input"` and `action=="block"`; else `"cards"` if `recommendations`; else `"text"`.
  - `blocking_decision(result: AgentResult) -> SafetyDecision | None`
  - `answer_markdown(answer_text: str) -> str` — replaces each `[amz-<hex>]` / `[W<n>]` token with Streamlit's badge markdown `:gray-badge[amz-<hex>]` / `:blue-badge[W<n>]`.
  - `table_rows(result: AgentResult, index: dict[str, ProductHit]) -> list[dict]` — keys: `Image, Product, Price, Price source, Unit price, Rating, Materials, Age, Availability, Source, Citations`.
  - `source_rows(result: AgentResult, index: dict[str, ProductHit]) -> list[dict]` — one per citation; keys `cite_id, kind, title, url, domain, snippet` (`snippet` = matching hit's `features_snippet` for private, web result snippet for web when found, else "").
  - `should_process_audio(data: bytes | None, last_digest: str | None) -> tuple[bool, str | None]` — `(True, sha256hex)` for new non-empty bytes, `(False, last_digest)` otherwise.

Pinned display values:
- `price_text`: `f"${price:,.2f}"`, or `"Price unavailable"` when `price is None`.
- `price_label`: `"2020 catalog"` for `catalog`; `"live"` for `live`; for `catalog+live`: `f"live · was ${catalog_price:,.2f}"` when `catalog_price` differs from `price`, else `"live"`.
- `rating_text`: rating = `rec.rating`, else the hit's `rating`; with the hit's `rating_count`: `f"★ {rating:.1f} · {count:,} ratings"`; without a count: `f"★ {rating:.1f}"`; no rating: `"No rating"`.
- `chips`: materials (as given), then `age_range` if set, then availability: `in_stock`→`"In stock"`, `out_of_stock`→`"Out of stock"`, `limited`→`"Limited stock"`, otherwise `"Stock unknown"`.
- `unit_price_text`: join with `" · "` of `f"${price_per_oz:.2f} / oz"` and `f"${price_per_piece:.2f} / piece"` (each when set); `None` when neither.
- `image_url`: the hit's `image_url` split on `|`, first non-empty part stripped, kept only if it starts with `http`; else `None`.
- Table `Rating`: same text as `rating_text`; `Source`: `"Private + Live"` when `price_source != "catalog"`, else `"Private"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_voice_ui_view.py`, loading `tests/fixtures/sample_agent_result.json` and `sample_rag_results.json`. A helper `with_rag(result, hits)` returns a copy whose first `rag.search` call has `result={"results": hits}`. Tests (assert the exact pinned strings above):
  - `test_turn_kind_cards_blocked_and_text` (fixture → `"cards"`; input block decision added → `"blocked"`; no recs → `"text"`)
  - `test_evidence_index_spans_turns_and_newest_wins` (turn 1 has the hit, turn 2 has `result=None` → still found; a later hit with another title overwrites)
  - `test_card_uses_earlier_turn_evidence_for_image_and_snippet` (follow-up result without rag call, index from both turns → `image_url == "https://images-na.ssl-images-amazon.com/images/I/51QdWv8MPSL.jpg"`)
  - `test_price_labels` (catalog → `"2020 catalog"`; catalog+live 19.99→22.99 → `"live · was $19.99"`; live → `"live"`; price None → `"Price unavailable"`)
  - `test_rating_text_never_invents` (None → `"No rating"`; 4.6 + 1234 → `"★ 4.6 · 1,234 ratings"`; 4.6 no count → `"★ 4.6"`)
  - `test_image_url_takes_first_of_joined_urls_and_drops_non_http` (`"https://a.jpg|https://b.jpg"` → `"https://a.jpg"`; `"n/a"` → `None`)
  - `test_chips_and_unit_price` (materials + age + `"In stock"`; `None` availability → `"Stock unknown"`; per piece 1.99 → `"$1.99 / piece"`)
  - `test_answer_markdown_turns_citations_into_badges` (`"Pick [amz-e757234fce03] now [W1]."` → `"Pick :gray-badge[amz-e757234fce03] now :blue-badge[W1]."`)
  - `test_table_rows_and_source_rows_match_recommendations_and_citations` (row count, `Source` values, private snippet equals the hit's `features_snippet`)
  - `test_should_process_audio_only_once_per_recording` (`(None, None)` → `(False, None)`; new bytes → `(True, d)`; same bytes with `d` → `(False, d)`; other bytes → `(True, d2 != d)`)
- [ ] **Step 2: Run** `uv run pytest tests/test_voice_ui_view.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement** `app/components/view.py` with the interfaces and pinned values above.
- [ ] **Step 4: Run** `uv run pytest tests/test_voice_ui_view.py -q` → PASS.
- [ ] **Step 5: Commit** `git add app tests/test_voice_ui_view.py && git commit -m "D: UI view model (cards, evidence index, citations, table rows)"`

---

### Task 3: HTML cards and styles (`app/components/cards.py`, `app/styles.css`)

**Files:**
- Create: `app/components/cards.py`, `app/styles.css`
- Test: `tests/test_voice_ui_cards.py`

**Interfaces:**
- Consumes: `CardView` (Task 2), `SafetyDecision`.
- Produces: `product_card_html(card: CardView) -> str`; `card_row_html(cards: list[CardView]) -> str` (one `<div class="vc-cards">` wrapping the cards); `safety_notice_html(decision: SafetyDecision | None, reply: str) -> str`; `css() -> str` (contents of `app/styles.css` wrapped in `<style>`); `PLACEHOLDER_IMAGE: str` (an inline SVG data URI).

Card markup contract (classes the CSS and tests rely on): root `div.vc-card`; `img.vc-card-img`; `div.vc-title`; `div.vc-brand`; `span.vc-price` plus `span.vc-badge` holding `price_label`, with extra class `vc-conflict` on the badge when `conflict_note` is set and `div.vc-note` holding the note; `div.vc-rating`; `span.vc-chip` per chip; `div.vc-why`; `span.vc-cite` per citation; `a.vc-live` with `target="_blank" rel="noopener"` when `live_url` is set. Safety notice: root `div.vc-safety` with a shield icon, the category (or "Safety") and the reply.

- [ ] **Step 1: Write the failing tests**:
  - `test_card_shows_all_fields` (a `CardView` with every field → each value appears; `vc-live` link present)
  - `test_card_escapes_markup_in_text` (title `'<script>alert(1)</script> & "Toys"'`, brand `"A&B <b>"` → no `<script>`/`<b>` in output; `&lt;script&gt;` and `&amp;` present)
  - `test_conflict_badge_and_note` (`conflict_note` set → `vc-conflict` class and note text; unset → neither)
  - `test_missing_image_uses_placeholder_and_no_live_link` (`image_url=None` → `PLACEHOLDER_IMAGE` in `src`; `live_url=None` → no `vc-live`)
  - `test_card_row_wraps_cards_in_rank_order`
  - `test_safety_notice_shows_category_and_escaped_reply`
- [ ] **Step 2: Run** `uv run pytest tests/test_voice_ui_cards.py -q` → FAIL.
- [ ] **Step 3: Implement** `cards.py` (f-strings + `html.escape` on every text field and attribute) and `styles.css` (card grid that wraps to one column on narrow widths, rounded corners, soft border and shadow, badge/chip/cite pill styles, amber conflict badge, safety notice with a tinted background).
- [ ] **Step 4: Run** `uv run pytest tests/test_voice_ui_cards.py -q` → PASS.
- [ ] **Step 5: Commit** `git add app tests/test_voice_ui_cards.py && git commit -m "D: HTML product cards, safety notice and styles"`

---

### Task 4: Evaluation summary loading (`app/components/eval_tab.py`)

**Files:**
- Create: `app/components/eval_tab.py`
- Test: `tests/test_voice_ui_eval.py`

**Interfaces:**
- Produces: `load_summary(results_dir: Path, fixture: Path) -> tuple[EvalSummary, bool, str | None]` returning `(summary, is_sample, warning)`; `render_eval_tab(results_dir: Path = REPO_ROOT / "eval/results", fixture: Path = REPO_ROOT / "tests/fixtures/sample_eval_summary.json") -> None` (Streamlit: "sample data" `st.info` banner when `is_sample`, `st.warning(warning)` when set; metrics as `st.metric` in columns grouped by `source`; pass rates by category and by stage as `st.bar_chart`; failures as `st.dataframe` (case, stage, summary, fixed in, run log); report links as markdown).

- [ ] **Step 1: Write the failing tests**: `test_real_summary_is_used_when_present` (valid `summary.json` in tmp dir → `is_sample False`, no warning); `test_missing_summary_falls_back_to_sample` (→ `is_sample True`, warning `None`); `test_invalid_summary_falls_back_with_warning` (`"{not json"` → `is_sample True`, warning mentions `summary.json`).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git add app tests/test_voice_ui_eval.py && git commit -m "D: evaluation tab with sample fallback"`

---

### Task 5: The app, agent panel and theme

**Files:**
- Create: `app/components/agent_panel.py`, `.streamlit/config.toml`
- Modify: `app/streamlit_app.py` (replace the placeholder)
- Test: `tests/test_voice_ui_app.py`

**Interfaces:**
- Consumes: Tasks 1–4; `settings` from `voice_commerce.config`.
- Produces: `render_agent_panel(turn: VoiceTurn, show_debug: bool) -> None`; the app script.

Theme (`.streamlit/config.toml`):
```toml
[theme]
base = "light"
primaryColor = "#10a37f"
font = "sans serif"
```

App behaviour (from the spec): `st.set_page_config(page_title="Voice Shopping Assistant", layout="wide")`; inject `cards.css()` once; tabs **Assistant** / **Evaluation**. Session state keys: `session_id`, `turns`, `last_audio_digest`. Sidebar: "New conversation" button, toggles "Speak answers" (on) and "Show debug" (off), configuration lines (LLM, embeddings, web provider, ASR provider/model, TTS provider/model/voice; empty model = "provider default"), and a caption when `AGENT_MOCK` or `TOOLS_MOCK` is on. Assistant tab: two columns (about 2:1); left = chat history then inputs (`st.audio_input`, `st.file_uploader` for wav/mp3/m4a/webm/ogg/flac, `st.chat_input`); right = `render_agent_panel` for the newest turn. Each turn renders inside a `try` so one bad turn shows `st.error` instead of breaking the page. `ASRError` → assistant message "Couldn't transcribe: <message>. Type your question instead." Progress via `st.status` updated by `on_stage` ("Transcribing…", "Thinking…", "Speaking…"). Per turn: user bubble with the transcript (voice turns add an expander `Transcript · <duration> s · <model>` listing `[start–end] text` segments); answer via `st.markdown(view.answer_markdown(...))`; for `cards` turns `st.html(card_row_html(...))`, a "Compare as table" toggle showing `st.dataframe(table_rows(...))` with `ImageColumn`/`LinkColumn`, and a "Sources" expander from `source_rows` (conflict notes highlighted); for `blocked` turns `st.html(safety_notice_html(...))`; `st.audio(speech.path, autoplay=<newest turn>)`, or the caption "Voice unavailable" when speaking is on and `speech is None`. Agent panel per the spec's "Agent panel" section.

- [ ] **Step 1: Write the failing tests** in `tests/test_voice_ui_app.py` using `AppTest.from_file("app/streamlit_app.py", default_timeout=30)`; a fixture monkeypatches `voice_commerce.pipeline.run_agent` with `voice_commerce.mocks.mock_run_agent`:
  - `test_page_loads_with_tabs_and_no_turns` (no exception; tabs labelled Assistant and Evaluation; no chat messages)
  - `test_typed_question_renders_cards_and_agent_panel` (`at.chat_input[0].set_value("wooden toy").run()` → two chat messages; an `html` element containing `vc-card`; agent panel shows the node names from the fixture trace)
  - `test_second_question_appends_a_turn` (→ four chat messages)
  - `test_agent_apology_result_renders_without_exception` (patch returns `AgentResult(run_id="x", session_id=..., transcript="hi", answer_text="Sorry, something went wrong.", spoken_summary="Sorry.")` → no exception, answer text shown)
  - `test_new_conversation_clears_turns`
  - `test_config_panel_never_shows_keys` (set `ELEVENLABS_API_KEY`-like value on `settings` via monkeypatch → value absent from every sidebar element)
  - `test_evaluation_tab_shows_sample_banner`
- [ ] **Step 2: Run** `uv run pytest tests/test_voice_ui_app.py -q` → FAIL.
- [ ] **Step 3: Implement** `agent_panel.py`, `streamlit_app.py`, `.streamlit/config.toml`.
- [ ] **Step 4: Run** `uv run pytest -q` → all pass.
- [ ] **Step 5: Live check**: `AGENT_MOCK=1 uv run streamlit run app/streamlit_app.py --server.headless true --server.port 8501` in the background; open `http://localhost:8501` with Playwright, type the demo question, screenshot the Assistant tab (cards, agent panel) and the Evaluation tab into the scratchpad; stop the server. Expected: cards with image, price badge and chips; no exception box.
- [ ] **Step 6: Commit** `git add app .streamlit tests/test_voice_ui_app.py && git commit -m "D: Streamlit app with chat, product cards, agent panel and evaluation tab"`
