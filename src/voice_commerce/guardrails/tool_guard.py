"""Tool-call and tool-result guardrails. Owner: E. C's retriever node calls them around every tool call.

check_tool_call: e.g. no PII or secrets in web queries; only the two allowed tools; sane argument ranges.
check_tool_result: web snippets are untrusted, so strip/flag embedded instructions ("ignore previous
instructions"), drop results from blocked domains, and return the sanitized result.
"""
from __future__ import annotations

from typing import Any

from voice_commerce.schemas import SafetyDecision


def check_tool_call(tool: str, args: dict[str, Any]) -> SafetyDecision:
    # TODO(E)
    return SafetyDecision(stage="tool_call", action="allow", provider="stub")


def check_tool_result(tool: str, result: dict[str, Any]) -> tuple[dict[str, Any], SafetyDecision]:
    # TODO(E): return (sanitized_result, decision)
    return result, SafetyDecision(stage="tool_result", action="allow", provider="stub")
