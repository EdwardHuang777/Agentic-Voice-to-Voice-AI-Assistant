"""What the agent did in one turn, shown inside the answer's "Agent steps" expander. Owner: D (T0MYYY)."""
from __future__ import annotations

import json
from html import escape

import streamlit as st

from app.components.view import md_text
from voice_commerce.schemas import TraceEvent, VoiceTurn

_ACTION_COLOR = {"allow": "green", "caution": "orange", "block": "red"}
_VERDICT_COLOR = {"pass": "green", "revise": "orange", "fail": "red"}


def _ms(value: float) -> str:
    return f"{value / 1000:.1f} s" if value >= 1000 else f"{value:.0f} ms"


def timeline_markdown(trace: list[TraceEvent]) -> str:
    """One line per node; node names and summaries are HTML-escaped (they carry user-derived text)."""
    slowest = max(trace, key=lambda e: e.latency_ms) if trace else None
    lines = []
    for ev in trace:
        mark = "🐢" if ev is slowest and len(trace) > 1 else "✓"
        line = f"{mark} **{escape(ev.node)}** · {_ms(ev.latency_ms)}"
        if ev.summary:
            line += f"  \n<small>{md_text(escape(ev.summary))}</small>"
        lines.append(line)
    return "  \n".join(lines)


def steps_label(turn: VoiceTurn) -> str:
    total = turn.asr_latency_ms + turn.agent_latency_ms + turn.tts_latency_ms
    return f"Agent steps · {_ms(total)}"


def render_agent_steps(turn: VoiceTurn, show_debug: bool) -> None:
    """Body of the "Agent steps" expander. No expanders inside (Streamlit forbids nesting them)."""
    r = turn.result

    asr = _ms(turn.asr_latency_ms) if turn.transcript.backend != "typed" else "typed"
    tts = _ms(turn.tts_latency_ms) if turn.speech else "–"
    st.markdown(f"**Latency** &nbsp; :gray-badge[ASR {asr}] :gray-badge[Agent {_ms(turn.agent_latency_ms)}] "
                f":gray-badge[TTS {tts}]", unsafe_allow_html=True)

    if r.trace:
        with st.container(border=True):
            st.markdown(timeline_markdown(r.trace), unsafe_allow_html=True)
    else:
        st.caption("No steps recorded for this turn.")

    if r.tool_calls:
        st.markdown("**Tool calls**")
        st.dataframe([{
            "tool": c.tool, "args": json.dumps(c.args, ensure_ascii=False)[:120], "latency": _ms(c.latency_ms),
            "cached": "yes" if c.cached else "no", "results": c.result_count, "status": "ok" if c.ok else (c.error or "error"),
        } for c in r.tool_calls], hide_index=True, use_container_width=True)

    if r.safety:
        st.markdown("**Safety**  \n" + "  \n".join(
            f":{_ACTION_COLOR.get(d.action, 'gray')}-badge[{d.action}] {d.stage}"
            + (f" · {d.category.replace('_', ' ')}" if d.category else "") for d in r.safety))

    if r.critic:
        st.markdown(f"**Critic** :{_VERDICT_COLOR.get(r.critic.verdict, 'gray')}-badge[{r.critic.verdict}]"
                    + (" · grounded" if r.critic.grounded else " · not grounded"))
        if r.critic.notes:
            st.caption(md_text(r.critic.notes))

    if r.intent:
        st.caption("Intent")
        st.json(r.intent.model_dump(mode="json"), expanded=False)
    if r.plan:
        st.caption("Plan")
        st.json(r.plan.model_dump(mode="json"), expanded=False)
    if show_debug:
        st.caption("Raw result (debug)")
        st.json(r.model_dump(mode="json"), expanded=False)
    st.caption(f"{r.model or 'model n/a'} · run {r.run_id} · {_ms(r.total_latency_ms)} total")
