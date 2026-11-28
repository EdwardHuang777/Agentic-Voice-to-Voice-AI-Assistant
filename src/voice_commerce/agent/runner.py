"""Public entry point of the agent. Owner: C. Used by the UI (D), the voice pipeline (D) and evaluation (E).

Contract
--------
run_agent(text: str, session_id: str = "default") -> AgentResult      (sync; one user turn)
reset_session(session_id: str = "default") -> None                     (forget conversation memory)

With AGENT_MOCK=1, run_agent returns the fixture in tests/fixtures/sample_agent_result.json
(implemented below) so the UI and eval harness can be built before the graph exists.

CLI:  python -m voice_commerce.agent.runner "wooden toy for a 3 year old under $25"
"""
from __future__ import annotations

import sys

from voice_commerce.config import settings
from voice_commerce.mocks import mock_run_agent
from voice_commerce.schemas import AgentResult


def run_agent(text: str, session_id: str = "default") -> AgentResult:
    if settings.agent_mock:
        return mock_run_agent(text, session_id)
    raise NotImplementedError("TODO(C): invoke build_graph() with thread_id=session_id, return AgentResult")


def reset_session(session_id: str = "default") -> None:
    if settings.agent_mock:
        return
    raise NotImplementedError("TODO(C)")


if __name__ == "__main__":
    print(run_agent(" ".join(sys.argv[1:]) or "wooden toy for a 3 year old under $25").model_dump_json(indent=2))
