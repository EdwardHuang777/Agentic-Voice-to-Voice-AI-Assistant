"""What the agent did in one turn: one collapsed line above the answer, like Claude's "Searched the web ›".
Owner: D (T0MYYY). Pure function returning HTML for `st.html`; node summaries carry user-derived text, so they are
escaped.
"""
from __future__ import annotations

from html import escape

from voice_commerce.schemas import AgentResult, VoiceTurn

_STEP_NAMES = {
    "input_guard": "Checked the request is safe",
    "pii_judge": "Checked names in the request",
    "router": "Understood the request",
    "planner": "Planned the search",
    "retriever": "Searched",
    "reconciler": "Compared catalog and live prices",
    "answerer": "Wrote the answer",
    "needs_judge": "Checked the products against your requirements",
    "output_guard": "Final safety check",
    "finalize": "Saved the conversation",
}


def _ms(value: float) -> str:
    return f"{value / 1000:.1f} s" if value >= 1000 else f"{value:.0f} ms"


def _headline(r: AgentResult) -> str:
    if any(d.stage == "input" and d.action == "block" for d in r.safety):
        return "Blocked by the safety check"
    tools = {c.tool for c in r.tool_calls}
    if {"rag.search", "web.search"} <= tools:
        return "Searched the catalog and live prices"
    if "rag.search" in tools:
        return "Searched the catalog"
    if "web.search" in tools:
        return "Checked live prices"
    return "Answered from the conversation"


def steps_html(turn: VoiceTurn) -> str:
    r, t = turn.result, turn.transcript
    agent_ms = max(turn.agent_latency_ms, r.total_latency_ms)   # the agent's own timing when it reports one
    total = turn.asr_latency_ms + agent_ms + turn.tts_latency_ms
    rows = []
    if t.backend != "typed" and t.segments:
        heard = " ".join(f"[{s.start:.1f}–{s.end:.1f}s] {s.text}" for s in t.segments)
        rows.append(("Heard", heard, turn.asr_latency_ms))
    for ev in r.trace:
        rows.append((_STEP_NAMES.get(ev.node, ev.node), ev.summary, ev.latency_ms))
    if turn.speech:
        rows.append(("Spoke the summary", f"{turn.speech.duration_s or 0:.1f} s of audio", turn.tts_latency_ms))
    steps = "".join(
        f'<li><span class="vc-step-name">{escape(name)}</span>'
        + (f'<span class="vc-step-detail">{escape(detail)}</span>' if detail else "")
        + f'<span class="vc-step-ms">{_ms(ms)}</span></li>' for name, detail, ms in rows)
    tools = "".join(
        f'<li><span class="vc-mono">{escape(c.tool)}</span> '
        f'<span class="vc-step-detail">{escape(str(c.args.get("query", "")))}</span>'
        f'<span class="vc-step-ms">{c.result_count} results · {_ms(c.latency_ms)}'
        f'{" · cached" if c.cached else ""}{"" if c.ok else " · " + escape(c.error or "error")}</span></li>'
        for c in r.tool_calls)
    return (
        f'<details class="vc-steps"><summary>{escape(_headline(r))} · {_ms(total)}</summary>'
        f'<ol class="vc-step-list">{steps}</ol>'
        + (f'<div class="vc-step-head">Tool calls</div><ul class="vc-step-list">{tools}</ul>' if tools else "")
        + "</details>"
    )
