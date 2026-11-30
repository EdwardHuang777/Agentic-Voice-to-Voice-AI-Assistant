"""finalize node: builds the AgentResult for every path and updates session memory. Owner: C (Leo37257)."""
from __future__ import annotations

import time

from voice_commerce.agent import replies
from voice_commerce.agent.nodes._common import trace, truncate_words
from voice_commerce.llm.provider import model_name
from voice_commerce.logging_utils import write_run
from voice_commerce.schemas import AgentResult


def finalize_node(state: dict) -> dict:
    t0 = time.perf_counter()
    text = state.get("answer_text") or replies.APOLOGY
    tr = trace(state, "finalize", t0, state.get("final_kind") or "answer")
    result = AgentResult(
        run_id=state["run_id"], session_id=state["session_id"], transcript=state.get("masked") or "",
        answer_text=text, spoken_summary=truncate_words(text), display="text", trace=tr,
        tool_calls=state.get("tool_calls", []), safety=state.get("safety", []), prompts_used=state.get("prompts_used", []),
        model=model_name("default"), total_latency_ms=round((time.perf_counter() - state["started_at"]) * 1000, 1),
    )
    try:
        write_run(result)
    except OSError:
        pass
    return {"result": result.model_dump(mode="json"), "trace": tr}
