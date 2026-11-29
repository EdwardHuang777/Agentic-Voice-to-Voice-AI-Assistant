"""Streamlit UI. Owner: D (T0MYYY).   Run: make app   (AGENT_MOCK=1 for the fixture result, no keys needed)

Chat-style voice shopping assistant: mic / upload / text in; each answer rendered as product cards, a safety
notice or plain text; the right column shows what the agent did; a second tab shows the evaluation results.
Backend calls go only through D (T0MYYY)'s pipeline (run_voice_turn / run_text_turn).
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))  # `streamlit run` only puts app/ on the path

import streamlit as st  # noqa: E402

from app.components import cards, view  # noqa: E402
from app.components.turns import commit_turn  # noqa: E402
from app.components.agent_panel import render_agent_panel  # noqa: E402
from app.components.eval_tab import render_eval_tab  # noqa: E402
from voice_commerce import config  # noqa: E402
from voice_commerce.pipeline import run_text_turn, run_voice_turn  # noqa: E402
from voice_commerce.schemas import VoiceTurn  # noqa: E402

AUDIO_TYPES = ["wav", "mp3", "m4a", "webm", "ogg", "flac"]

st.set_page_config(page_title="Voice Shopping Assistant", page_icon="🛍️", layout="wide")
st.html(cards.css())

state = st.session_state
state.setdefault("session_id", uuid.uuid4().hex[:12])
state.setdefault("turns", [])            # VoiceTurn, or str for a turn that failed before the agent (ASR error)
state.setdefault("last_mic_digest", None)
state.setdefault("last_upload_digest", None)
state.setdefault("autoplayed_run_id", None)
state.setdefault("pending_text", None)    # typed question not yet stored as a turn (survives an aborted run)
state.setdefault("widget_gen", 0)         # bumped by "New conversation" so the mic/upload widgets reset


def new_conversation() -> None:
    state.session_id = uuid.uuid4().hex[:12]
    state.turns = []
    state.autoplayed_run_id = None
    state.pending_text = None
    state.last_mic_digest = state.last_upload_digest = None
    state.widget_gen += 1


# ── sidebar ────────────────────────────────────────────────────────────────────────────────────
settings = config.settings
with st.sidebar:
    st.markdown("### 🛍️ Voice Shopping Assistant")
    st.button("New conversation", icon="➕", use_container_width=True, on_click=new_conversation)
    speak = st.toggle("Speak answers", value=True)
    show_debug = st.toggle("Show debug", value=False)
    st.markdown("**Configuration**")
    st.caption("  \n".join([
        f"LLM: {settings.llm_model}" + (f" (fast: {settings.llm_model_fast})" if settings.llm_model_fast else ""),
        f"Embeddings: {settings.embedding_model}",
        f"Web search: {settings.web_search_provider}",
        f"ASR: {settings.asr_provider} · {settings.asr_model or 'provider default'}",
        (f"TTS: {settings.tts_provider} · {settings.tts_model or 'provider default'} · "
         f"voice {settings.tts_voice or 'provider default'}"),
    ]))
    mocks = [name for name, on in (("AGENT_MOCK", settings.agent_mock), ("TOOLS_MOCK", settings.tools_mock)) if on]
    if mocks:
        st.caption(f"⚠️ {' and '.join(mocks)} on: answers use fixture data.")
    st.caption(f"Session {state.session_id}")


# ── turns ──────────────────────────────────────────────────────────────────────────────────────
def render_turn(turn: VoiceTurn, index: dict, newest: bool) -> None:
    r, t = turn.result, turn.transcript
    with st.chat_message("user"):
        st.markdown(view.md_text(t.text) if t.text else "_(no speech detected)_")
        if t.backend != "typed" and t.segments:
            label = f"Transcript · {t.duration_s or t.segments[-1].end:.1f} s · {t.model or t.backend}"
            with st.expander(label):
                st.caption("  \n".join(f"[{s.start:.2f}–{s.end:.2f}] {view.md_text(s.text)}" for s in t.segments))
    with st.chat_message("assistant"):
        kind = view.turn_kind(r)
        if kind == "blocked":
            st.html(cards.safety_notice_html(view.blocking_decision(r), r.answer_text))
        else:
            st.markdown(view.answer_markdown(r.answer_text))
        if kind == "cards":
            st.html(cards.card_row_html(view.card_views(r, index)))
            if st.toggle("Compare as table", key=f"table-{r.run_id}"):
                st.dataframe(view.table_rows(r, index), hide_index=True, use_container_width=True,
                             column_config={"Image": st.column_config.ImageColumn(width="small")})
            sources = view.source_rows(r, index)
            if sources:
                with st.expander(f"Sources ({len(sources)})"):
                    for rec in r.reconciliations:
                        if rec.conflict and rec.note:
                            st.warning(view.md_text(rec.note), icon="⚠️")
                    for s in sources:
                        if s["kind"] == "web":
                            st.markdown(f":blue-badge[{s['cite_id']}] [{view.md_text(s['title'])}]({s['url']})"
                                        f" · {s['domain']}")
                        else:
                            st.markdown(f":gray-badge[{s['cite_id']}] **{view.md_text(s['title'])}** · private catalog")
                        if s["snippet"]:
                            st.caption(view.md_text(s["snippet"]))
        if turn.speech:
            autoplay = newest and state.autoplayed_run_id != r.run_id
            st.audio(turn.speech.path, autoplay=autoplay)
            if autoplay:
                state.autoplayed_run_id = r.run_id
        elif speak:
            st.caption("🔇 Voice unavailable for this answer.")


def run_turn(fn, payload, status_box, **commit_kwargs) -> None:
    # No Streamlit call between the pipeline returning and the turn being stored (see app/components/turns.py).
    status = status_box.status("Listening, thinking and answering…", expanded=False)
    commit_turn(state, fn, payload, speak=speak, **commit_kwargs)
    status.update(label="Done", state="complete")


# ── page ───────────────────────────────────────────────────────────────────────────────────────
tab_chat, tab_eval = st.tabs(["Assistant", "Evaluation"])

with tab_chat:
    chat_col, panel_col = st.columns([2, 1], gap="large")
    with chat_col:
        history = st.container()
        status_box = st.container()
        mic_col, upload_col = st.columns([1, 1])
        audio = mic_col.audio_input("Speak your request", key=f"mic-{state.widget_gen}")
        upload = upload_col.file_uploader("…or upload a clip", type=AUDIO_TYPES, key=f"upload-{state.widget_gen}")
        typed = st.chat_input("Ask about a product, e.g. a wooden toy for a 3-year-old under $25")
    if typed:
        state.pending_text = typed

    mic_bytes = audio.getvalue() if audio else None
    upload_bytes = upload.getvalue() if upload else None
    new_mic, mic_digest = view.should_process_audio(mic_bytes, state.last_mic_digest)
    new_upload, upload_digest = view.should_process_audio(upload_bytes, state.last_upload_digest)
    if not mic_bytes:
        state.last_mic_digest = None
    if not upload_bytes:
        state.last_upload_digest = None
    if new_mic:
        run_turn(run_voice_turn, mic_bytes, status_box, digest_key="last_mic_digest", digest=mic_digest)
    elif new_upload:
        run_turn(run_voice_turn, upload_bytes, status_box, digest_key="last_upload_digest", digest=upload_digest)
    elif state.pending_text:
        run_turn(run_text_turn, state.pending_text, status_box, clears_pending=True)

    turns = [t for t in state.turns if isinstance(t, VoiceTurn)]
    index = view.evidence_index([t.result for t in turns])
    with history:
        if not state.turns:
            st.markdown("#### What are you shopping for?")
            st.caption("Hold the mic button and speak, upload a clip, or type below. "
                       "Answers come from our private toy & baby catalog, with live prices when you ask for them.")
        for i, item in enumerate(state.turns):
            if isinstance(item, str):
                with st.chat_message("assistant"):
                    st.error(item)
                continue
            try:
                render_turn(item, index, newest=i == len(state.turns) - 1)
            except Exception as e:  # one broken turn must not take the page down
                st.error(f"Couldn't display this turn ({e.__class__.__name__}).")
    with panel_col:
        render_agent_panel(turns[-1] if turns else None, show_debug)

with tab_eval:
    render_eval_tab()
