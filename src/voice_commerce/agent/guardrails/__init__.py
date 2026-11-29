"""Guardrails. Owner: C (Leo37257, internal to the agent; nobody else calls these).

All safety logic lives here: rules, keyword lists, and safe-reply wording. The graph's input_guard /
output_guard nodes and the retriever's tool checks call these functions and route on
`SafetyDecision.action`. They start as pass-through stubs (action='allow', provider='stub').
"""
from voice_commerce.agent.guardrails.input_guard import check_input
from voice_commerce.agent.guardrails.output_guard import check_output
from voice_commerce.agent.guardrails.policies import safe_reply
from voice_commerce.agent.guardrails.tool_guard import check_tool_call, check_tool_result

__all__ = ["check_input", "check_output", "check_tool_call", "check_tool_result", "safe_reply"]
