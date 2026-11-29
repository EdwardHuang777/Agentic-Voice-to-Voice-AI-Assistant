"""Tool-call and tool-result guardrails. Owner: C (Leo37257).

check_tool_call(tool, args)          -> SafetyDecision   (block = the call is not made)
check_tool_result(tool, result)      -> (sanitized_result, SafetyDecision)

Only the two MCP tools are allowed, web queries must not carry PII or secrets, and argument ranges
must be sane. Results: instruction-like text in snippets is removed (web pages can carry prompt
injection), and with WEB_ALLOWED_DOMAINS set, results from other domains are dropped.
"""
from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import urlparse

from voice_commerce.agent.guardrails import policies
from voice_commerce.agent.guardrails.audit import log_decision
from voice_commerce.config import settings
from voice_commerce.schemas import SafetyDecision

ALLOWED_TOOLS = {"rag.search", "web.search"}
_KEY_LIKE = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{12,}|api[_-]?key\s*[:=])", re.IGNORECASE)
_REMOVED = "[removed: instruction-like text]"


def _block(category: str, reason: str) -> SafetyDecision:
    d = SafetyDecision(stage="tool_call", action="block", category=category, reason=reason, provider="rules")
    log_decision(d)
    return d


def check_tool_call(tool: str, args: dict[str, Any]) -> SafetyDecision:
    if tool not in ALLOWED_TOOLS:
        return _block("unknown_tool", f"tool '{tool}' is not allowed")
    query = str(args.get("query", "")).strip()
    if not query:
        return _block("invalid_arguments", "empty query")
    if len(query) > 300:
        return _block("invalid_arguments", "query too long")
    if tool == "web.search":
        if policies.find_pii(query):
            return _block("pii", "PII in a web query")
        if _KEY_LIKE.search(query):
            return _block("secrets", "secret-like text in a web query")
        if not 1 <= int(args.get("max_results", 5)) <= 10:
            return _block("invalid_arguments", "max_results out of range")
    else:
        if not 1 <= int(args.get("k", 5)) <= 20:
            return _block("invalid_arguments", "k out of range")
        f = args.get("filters") or {}
        mp, age = f.get("max_price"), f.get("child_age_years")
        if mp is not None and not 0 <= float(mp) <= 10000:
            return _block("invalid_arguments", "max_price out of range")
        if age is not None and not 0 <= float(age) <= 18:
            return _block("invalid_arguments", "child_age_years out of range")
    d = SafetyDecision(stage="tool_call", action="allow", provider="rules")
    log_decision(d, {"tool": tool})
    return d


def _clean(text: str | None) -> tuple[str | None, bool]:
    if text and (any(rx.search(text) for rx in policies.INJECTION) or re.search(r"(?im)^\s*(assistant|system)\s*:", text)):
        return _REMOVED, True
    return text, False


def check_tool_result(tool: str, result: dict[str, Any]) -> tuple[dict[str, Any], SafetyDecision]:
    out = copy.deepcopy(result)
    flagged, dropped = 0, 0
    allow = settings.web_allowed_domain_list
    items = out.get("results") or []
    kept = []
    for item in items:
        if allow and tool == "web.search":
            host = (urlparse(item.get("url", "")).hostname or "").lower()
            if not any(host == d or host.endswith("." + d) for d in allow):
                dropped += 1
                continue
        for key in ("title", "snippet", "features_snippet"):
            if key in item:
                item[key], hit = _clean(item[key])
                flagged += hit
        kept.append(item)
    if "results" in out:
        out["results"] = kept
    if flagged or dropped:
        reason = f"{flagged} snippet(s) with instruction-like text removed; {dropped} off-allowlist result(s) dropped"
        d = SafetyDecision(stage="tool_result", action="caution", category="prompt_injection" if flagged else "blocked_domain",
                           reason=reason, provider="rules")
    else:
        d = SafetyDecision(stage="tool_result", action="allow", provider="rules")
    log_decision(d, {"tool": tool})
    return out, d
