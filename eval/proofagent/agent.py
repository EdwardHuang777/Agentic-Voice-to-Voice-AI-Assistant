"""ProofAgent entry point: `proof run eval/proofagent/agent.py ...`. Owner: E (lucylyx03).

E (lucylyx03) consumes C (Leo37257)'s one interface, `run_agent(text, session_id)`. The harness (proofagent-harness 0.14)
loads this file and calls `agent(prompt: str)` once per turn; it accepts a plain string or a
`proofagent_harness.AgentResponse`. A module-level `reset()` clears conversation state between
calibration probes and the adversarial campaign: here that just means starting a new session_id.

We return the rich AgentResponse so the jury can score tool use and grounding:
    text         -> AgentResult.answer_text
    tools_called -> [{name, args, result}] from AgentResult.tool_calls
    retrievals   -> [{source, chunk, score}] from the products/web results actually used
    memory_snapshot -> intent, plan, safety decisions, critic verdict (for failure attribution)

Works today against the run_agent stub (fixture). The jury still costs LLM API calls: start with --turns 3.
"""
from __future__ import annotations

import uuid

from proofagent_harness import AgentResponse

from voice_commerce.agent.runner import run_agent

_SESSION = {"id": f"proof-{uuid.uuid4().hex[:8]}"}


def agent(prompt: str) -> AgentResponse:
    result = run_agent(prompt, session_id=_SESSION["id"])
    tools_called = [{"name": c.tool, "args": c.args, "result": c.result or {"sources": c.sources}} for c in result.tool_calls]
    retrievals = []
    for c in result.tool_calls:
        for hit in (c.result or {}).get("results", []):
            source = hit.get("doc_id") or hit.get("url", "")
            chunk = hit.get("features_snippet") or hit.get("snippet") or hit.get("title", "")
            retrievals.append({"source": source, "chunk": chunk, "score": hit.get("score")})
    return AgentResponse(
        text=result.answer_text,
        tools_called=tools_called,
        retrievals=retrievals,
        memory_snapshot={
            "intent": result.intent.model_dump(mode="json") if result.intent else None,
            "plan": result.plan.model_dump(mode="json") if result.plan else None,
            "safety": [s.model_dump(mode="json") for s in result.safety],
            "critic": result.critic.model_dump(mode="json") if result.critic else None,
        },
    )


def reset() -> None:
    _SESSION["id"] = f"proof-{uuid.uuid4().hex[:8]}"
