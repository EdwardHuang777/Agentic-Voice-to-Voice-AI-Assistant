"""C's ONE exposed interface: the agent. Used by D (UI, voice pipeline) and E (evaluation).

    run_agent(text: str, session_id: str = "default") -> AgentResult      (sync; one user turn)

Conversation memory is keyed by `session_id`; a new conversation is simply a new session_id, so no
other function is needed.

STUB STATUS: returns tests/fixtures/sample_agent_result.json (real catalog products, a realistic
trace) so D and E can build everything today. C replaces the body. Consumers can still force the
fixture later with AGENT_MOCK=1, e.g. when a UI change shouldn't depend on a working graph.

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
    # TODO(C): build_graph() once (module cache), invoke with thread_id=session_id, return AgentResult.
    return mock_run_agent(text, session_id)


if __name__ == "__main__":
    print(run_agent(" ".join(sys.argv[1:]) or "wooden toy for a 3 year old under $25").model_dump_json(indent=2))
