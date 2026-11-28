"""Guardrails. Owner: E.  ALL safety logic, keyword lists, and safe-reply wording live in this package.

C's graph only calls these four functions and routes on `SafetyDecision.action`; it adds no safety
rules of its own. The signatures below are the contract. They ship as pass-through stubs
(action='allow', provider='stub') so C can wire them on day 1. E replaces the bodies, never the signatures.
"""
from voice_commerce.guardrails.input_guard import check_input
from voice_commerce.guardrails.output_guard import check_output
from voice_commerce.guardrails.policies import safe_reply
from voice_commerce.guardrails.tool_guard import check_tool_call, check_tool_result

__all__ = ["check_input", "check_tool_call", "check_tool_result", "check_output", "safe_reply"]
