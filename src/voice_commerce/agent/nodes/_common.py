"""Helpers shared by the graph nodes. Owner: C (Leo37257)."""
from __future__ import annotations

import time
from typing import Any

from voice_commerce.llm.prompts import load_prompt
from voice_commerce.schemas import TraceEvent

MAX_SPOKEN_WORDS = 40


def trace(state: dict, node: str, started: float, summary: str, **data: Any) -> list[dict]:
    """state['trace'] plus one readable TraceEvent for this node (shown in the UI, used by E (lucylyx03) to attribute failures)."""
    ev = TraceEvent(node=node, latency_ms=round((time.perf_counter() - started) * 1000, 1), summary=summary, data=data)
    return [*state.get("trace", []), ev.model_dump(mode="json")]


def system_prompt(*names: str) -> tuple[str, list[str]]:
    """prompts/system.md + the named node prompts, joined; and their 'name.md@hash' ids."""
    texts, ids = [], []
    for n in ("system", *names):
        t, pid = load_prompt(n)
        texts.append(t)
        ids.append(pid)
    return "\n\n".join(texts), ids


def add_prompts(state: dict, ids: list[str]) -> list[str]:
    used = list(state.get("prompts_used", []))
    used.extend(i for i in ids if i not in used)
    return used


def constraints_summary(c: dict) -> str:
    parts = []
    if c.get("budget_max") is not None:
        parts.append(f"budget≤{c['budget_max']:g}")
    if c.get("budget_min") is not None:
        parts.append(f"budget≥{c['budget_min']:g}")
    if c.get("child_age_years") is not None:
        parts.append(f"age {c['child_age_years']:g}")
    parts += c.get("materials", []) + c.get("features", [])
    if c.get("category"):
        parts.append(c["category"])
    if c.get("brand"):
        parts.append(c["brand"])
    if c.get("exclude"):
        parts.append("no " + "/".join(c["exclude"]))
    return ", ".join(parts) or "no constraints"


def truncate_words(text: str, n: int = MAX_SPOKEN_WORDS) -> str:
    words = text.split()
    if len(words) <= n:
        return text.strip()
    cut = " ".join(words[:n])
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[: end + 1] if end > 20 else cut.rstrip(",;:") + ".").strip()
