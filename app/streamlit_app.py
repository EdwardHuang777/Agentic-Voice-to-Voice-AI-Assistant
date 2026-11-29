"""Streamlit UI. Owner: D (T0MYYY).   Run: make app   (AGENT_MOCK=1 for the fixture result, no LLM key needed)

ChatGPT-style layout: the conversation in the centre, one composer pinned to the bottom (type, 🎙 record or
＋ attach a clip), each answer rendered as product cards, a safety notice or plain text, with a collapsible
"Agent steps" at its top. The evaluation results are a separate page in the sidebar.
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
from app.components.agent_panel import render_agent_steps, steps_label  # noqa: E402
from app.components.eval_tab import render_eval_tab  # noqa: E402
from app.components.turns import commit_turn  # noqa: E402
from voice_commerce import config  # noqa: E402
from voice_commerce.pipeline import run_text_turn, run_voice_turn  # noqa: E402
from voice_commerce.schemas import VoiceTurn  # noqa: E402

AUDIO_TYPES = ["wav", "mp3", "m4a", "webm", "ogg", "flac"]

st.set_page_config(page_title="Voice Shopping Assistant", page_icon="🛍️", layout="centered")
st.html(cards.css())

state = st.session_state
state.setdefault("session_id", uuid.uuid4().hex[:12])
state.setdefault("turns", [])            # VoiceTurn, or str for a turn that failed before the agent (ASR error)
state.setdefault("pending", None)        # ("voice", bytes) | ("text", str) submitted but not yet stored as a turn
state.setdefault("autoplayed_run_id", None)


def new_conversation() -> None:
    state.session_id = uuid.uuid4().hex[:12]
    state.turns = []
    state.pending = None
    state.autoplayed_run_id = None


# ── one turn ───────────────────────────────────────────────────────────────────────────────────
def render_turn(turn: VoiceTurn, index: dict, newest: bool, speak: bool, show_debug: bool) -> None:
    r, t = turn.result, turn.transcript
    with st.chat_message("user"):
        st.markdown(view.md_text(t.text) if t.text else "_(no speech detected)_")
        if t.backend != "typed" and t.segments:
            label = f"🎙 Transcript · {t.duration_s or t.segments[-1].end:.1f} s · {t.model or t.backend}"
            with st.expander(label):
                st.caption("  \n".join(f"[{s.start:.2f}–{s.end:.2f}] {view.md_text(s.text)}" for s in t.segments))
    with st.chat_message("assistant"):
        with st.expander(steps_label(turn), expanded=newest):
            render_agent_steps(turn, show_debug)
        kind = view.turn_kind(r)
        if kind == "blocked":
            st.html(cards.safety_notice_html(view.blocking_decision(r), r.answer_text))
        else:
            st.markdown(view.answer_markdown(r.answer_text))
        if turn.speech:
            autoplay = newest and state.autoplayed_run_id != r.run_id
            st.audio(turn.speech.path, autoplay=autoplay)
            if autoplay:
                state.autoplayed_run_id = r.run_id
        elif speak:
            st.caption("🔇 Voice unavailable for this answer.")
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


# ── pages ──────────────────────────────────────────────────────────────────────────────────────
def assistant_page() -> None:
    speak, show_debug = state.get("speak", True), state.get("show_debug", False)
    submission = st.chat_input("Ask about a product, or tap 🎙 to speak", accept_audio=True,
                               accept_file=True, file_type=AUDIO_TYPES)
    if submission:   # each submission is returned once; keep it until it is stored as a turn
        audio = submission.get("audio") or next(iter(submission.get("files") or []), None)
        if audio is not None:
            state.pending = ("voice", audio.getvalue())
        elif (submission.get("text") or "").strip():
            state.pending = ("text", submission["text"].strip())

    turns = [t for t in state.turns if isinstance(t, VoiceTurn)]
    index = view.evidence_index([t.result for t in turns])
    if not state.turns and not state.pending:
        st.markdown("## What are you shopping for?")
        st.caption("Tap the 🎙 in the box below and speak (✓ sends it), attach a recording with ＋, or just type. "
                   "Answers come from our private toy & baby catalog, with live prices when you ask for them.")
    for i, item in enumerate(state.turns):
        if isinstance(item, str):
            with st.chat_message("assistant"):
                st.error(item)
            continue
        try:
            render_turn(item, index, newest=i == len(state.turns) - 1, speak=speak, show_debug=show_debug)
        except Exception as e:  # one broken turn must not take the page down
            st.error(f"Couldn't display this turn ({e.__class__.__name__}).")

    if state.pending:
        kind, payload = state.pending
        with st.chat_message("user"):
            st.markdown("🎙 _(voice message)_" if kind == "voice" else view.md_text(payload))
        with st.chat_message("assistant"):
            # No Streamlit call between the pipeline returning and the turn being stored (see turns.py).
            with st.spinner("Listening, thinking and answering…"):
                commit_turn(state, run_voice_turn if kind == "voice" else run_text_turn, payload, speak=speak)
        st.rerun()


def evaluation_page() -> None:
    st.title("Evaluation")
    render_eval_tab()


# ── sidebar + navigation ───────────────────────────────────────────────────────────────────────
page = st.navigation([st.Page(assistant_page, title="Assistant", icon="💬", default=True),
                      st.Page(evaluation_page, title="Evaluation", icon="📊", url_path="evaluation")])
settings = config.settings
with st.sidebar:
    st.button("New conversation", icon="➕", use_container_width=True, on_click=new_conversation)
    st.toggle("Speak answers", value=True, key="speak")
    st.toggle("Show debug", value=False, key="show_debug")
    with st.expander("Configuration"):
        st.caption("  \n".join([
            f"LLM: {settings.llm_model}" + (f" (fast: {settings.llm_model_fast})" if settings.llm_model_fast else ""),
            f"Embeddings: {settings.embedding_model}",
            f"Web search: {settings.web_search_provider}",
            f"ASR: {settings.asr_provider} · {settings.asr_model or 'provider default'}",
            (f"TTS: {settings.tts_provider} · {settings.tts_model or 'provider default'} · "
             f"voice {settings.tts_voice or 'provider default'}"),
            f"Session {state.session_id}",
        ]))
    mocks = [name for name, on in (("AGENT_MOCK", settings.agent_mock), ("TOOLS_MOCK", settings.tools_mock)) if on]
    if mocks:
        st.caption(f"⚠️ {' and '.join(mocks)} on: answers use fixture data.")
page.run()
