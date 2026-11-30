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
from app.components.agent_panel import steps_html  # noqa: E402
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
def render_turn(turn: VoiceTurn, index: dict, newest: bool) -> None:
    r, t = turn.result, turn.transcript
    with st.chat_message("user"):
        st.markdown(view.md_text(t.text) if t.text else "_(no speech detected)_")
    with st.chat_message("assistant"):
        st.html(steps_html(turn))
        layout = view.display_of(r)       # chosen by the agent; derived like before when it didn't set one
        if layout == "safety":
            st.html(cards.safety_notice_html(view.blocking_decision(r), r.answer_text))
        elif layout == "text":
            st.markdown(view.answer_markdown(r.answer_text, r.citations))
        else:
            st.markdown(view.lead_markdown(r))
            if r.caveats:
                st.html(cards.caveats_html(r.caveats))
            card_list = view.card_views(r, index)
            records = view.citation_records(r, index)
            table = cards.comparison_table_html(view.table_rows(r, index), records) if len(card_list) > 1 else ""
            if layout == "single_product":
                st.html(cards.single_card_html(card_list[0]))
            elif layout == "comparison":
                st.html(table)
                st.html(cards.card_row_html(card_list))
            else:
                st.html(cards.card_row_html(card_list))
                if table:
                    st.html(table)
            sources = [records.get(s["cite_id"], s) if s["kind"] == "private" else s for s in view.source_rows(r, index)]
            if table:
                sources = [s for s in sources if s["kind"] == "web"]   # private doc ids are in the table already
            if sources:
                st.html(cards.sources_html(sources))
        if turn.speech:
            autoplay = newest and state.autoplayed_run_id != r.run_id
            st.audio(turn.speech.path, autoplay=autoplay)
            if autoplay:
                state.autoplayed_run_id = r.run_id
        if r.follow_up and r.answer_lead and layout not in ("safety", "text"):
            st.html(cards.follow_up_html(r.follow_up))


# ── pages ──────────────────────────────────────────────────────────────────────────────────────
def assistant_page() -> None:
    submission = st.chat_input("Ask anything", accept_audio=True, accept_file=True, file_type=AUDIO_TYPES)
    if submission:   # each submission is returned once; keep it until it is stored as a turn
        audio = submission.get("audio") or next(iter(submission.get("files") or []), None)
        if audio is not None:
            state.pending = ("voice", audio.getvalue())
        elif (submission.get("text") or "").strip():
            state.pending = ("text", submission["text"].strip())

    turns = [t for t in state.turns if isinstance(t, VoiceTurn)]
    index = view.evidence_index([t.result for t in turns])
    if not state.turns and not state.pending:
        st.html('<div class="vc-hero">What are you shopping for?</div>')
    for i, item in enumerate(state.turns):
        if isinstance(item, str):
            with st.chat_message("assistant"):
                st.error(item)
            continue
        try:
            render_turn(item, index, newest=i == len(state.turns) - 1)
        except Exception as e:  # one broken turn must not take the page down
            st.error(f"Couldn't display this turn ({e.__class__.__name__}).")

    if state.pending:
        kind, payload = state.pending
        with st.chat_message("user"):
            heard = st.empty()
            heard.markdown("🎙 Voice message" if kind == "voice" else view.md_text(payload))
        with st.chat_message("assistant"):
            status = st.empty()
            # The transcript replaces "Voice message" as soon as ASR returns, and the line below names the stage
            # that is running. Voice in, voice out; typed in, text out (as in ChatGPT). No Streamlit call between
            # the pipeline returning and the turn being stored (see turns.py).
            callbacks = {"on_stage": lambda stage: status.html(cards.progress_html(stage))}
            if kind == "voice":
                callbacks["on_transcript"] = lambda t: heard.markdown(view.md_text(t.text))
            status.html(cards.progress_html("asr" if kind == "voice" else "agent"))
            commit_turn(state, run_voice_turn if kind == "voice" else run_text_turn, payload,
                        speak=kind == "voice", **callbacks)
        st.rerun()


def evaluation_page() -> None:
    st.title("Evaluation")
    render_eval_tab()


# ── sidebar + navigation ───────────────────────────────────────────────────────────────────────
page = st.navigation([st.Page(assistant_page, title="Assistant", icon=":material/chat_bubble:", default=True),
                      st.Page(evaluation_page, title="Evaluation", icon=":material/monitoring:",
                              url_path="evaluation")])
with st.sidebar:
    st.button("New chat", icon=":material/edit_square:", use_container_width=True, on_click=new_conversation)
    settings = config.settings
    if settings.agent_mock or settings.tools_mock:
        st.caption("Demo data (AGENT_MOCK / TOOLS_MOCK on)")
page.run()
