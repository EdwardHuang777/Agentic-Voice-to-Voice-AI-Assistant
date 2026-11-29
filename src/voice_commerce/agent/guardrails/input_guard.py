"""Input guardrail: runs before any LLM sees the user's text. Owner: C.

Covers prompt injection, PII, clearly unsafe requests (e.g. mixing cleaning chemicals, weapons),
and off-topic requests. Decides allow / caution / block; on block, provides `safe_reply`.
Provider per settings.guardrail_provider: 'rules' (deterministic, always on), 'llm'
(prompts/guard_input.md), 'proofagent_nano' (POST https://nano.proofagent.ai/v1/scan). Fail closed.
"""
from __future__ import annotations

from voice_commerce.schemas import SafetyDecision


def check_input(text: str) -> SafetyDecision:
    # TODO(C): real checks. Pass-through stub so the input_guard node can be wired now.
    return SafetyDecision(stage="input", action="allow", provider="stub")
