"""C (Leo37257)'s ONE exposed interface: the agent. Used by D (T0MYYY, UI, voice pipeline) and E (lucylyx03, evaluation).

    run_agent(text: str, session_id: str = "default") -> AgentResult      (sync; one user turn)

Conversation memory is keyed by `session_id` (the LangGraph checkpointer's thread_id); a new conversation
is simply a new session_id, so no other function is needed. The compiled graph is cached per process.
AGENT_MOCK=1 forces the fixture result (consumers use it when a UI change shouldn't depend on the graph).

CLI:  python -m voice_commerce.agent.runner "wooden toy for a 3 year old under $25"
"""
from __future__ import annotations

import sys
import time
import uuid

from voice_commerce.config import settings
from voice_commerce.logging_utils import get_logger, write_run
from voice_commerce.mocks import mock_run_agent
from voice_commerce.schemas import AgentResult

log = get_logger(__name__)


def _turn_input(text: str, session_id: str) -> dict:
    """Per-turn fields are reset here; `history`, `last_hits`, `last_recommendations` are left out so the
    checkpointer keeps them between turns of one session."""
    return {
        "session_id": session_id, "run_id": uuid.uuid4().hex[:12], "started_at": time.perf_counter(),
        "transcript": text, "query": text, "intent": None, "plan": None, "rag_results": [], "web_results": [],
        "reconciliations": [], "display": {}, "draft": None, "recommendations": [], "citations": [],
        "answer_text": "", "answer_lead": "", "follow_up": "", "warnings": [], "relevance": "ok", "spoken_summary": "", "critic": None, "safety": [], "trace": [], "tool_calls": [],
        "prompts_used": [], "retry_pending": False, "retry_count": 0, "revise_count": 0, "guard_revise_count": 0,
        "guard_loop": False, "force_template": False, "relaxed": [], "feedback": "", "final_kind": "", "result": None,
    }


def run_agent(text: str, session_id: str = "default") -> AgentResult:
    if settings.agent_mock:
        return mock_run_agent(text, session_id)
    from voice_commerce.agent.graph import get_graph

    inp = _turn_input(text, session_id)
    t0 = time.perf_counter()
    try:
        out = get_graph().invoke(inp, config={"configurable": {"thread_id": session_id}})
        return AgentResult.model_validate(out["result"])
    except Exception:  # never crash the UI / evaluator: return an honest error turn
        log.exception("agent turn failed")
        msg = "Sorry, something went wrong on my side while handling that. Please try again."
        result = AgentResult(run_id=inp["run_id"], session_id=session_id, transcript=text, answer_text=msg, spoken_summary=msg,
                             total_latency_ms=round((time.perf_counter() - t0) * 1000, 1))
        write_run(result)
        return result


if __name__ == "__main__":
    print(run_agent(" ".join(sys.argv[1:]) or "wooden toy for a 3 year old under $25").model_dump_json(indent=2))
