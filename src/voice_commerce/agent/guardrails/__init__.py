"""Guardrails. Owner: C (Leo37257, internal to the agent).

Deterministic rules (`policies`: injection, secrets, self-harm, child emergency, chemical mixing, weapons, PII
formats, secret echo) always run; ProofAgent Nano (`proofagent`) checks the user message, web results and the
reply. Tool calls and results are checked by `tool_guard`. Any block wins.
"""
from voice_commerce.agent.guardrails.policies import check_input_rules, mask_pii, safe_reply
from voice_commerce.agent.guardrails.tool_guard import check_tool_call, check_tool_result

__all__ = ["check_input_rules", "check_tool_call", "check_tool_result", "mask_pii", "safe_reply"]
