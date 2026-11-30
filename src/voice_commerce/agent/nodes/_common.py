"""Helpers shared by the graph nodes. Owner: C (Leo37257)."""
from __future__ import annotations

import re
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


def truncate_words(text: str, n: int = MAX_SPOKEN_WORDS) -> str:
    words = text.split()
    if len(words) <= n:
        return text.strip()
    cut = " ".join(words[:n])
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[: end + 1] if end > 20 else cut.rstrip(",;:") + ".").strip()


_PLACEHOLDER = re.compile(r"\[([A-Z_]+):[A-Z_]+#\d+\](?:\s+\[\1:[A-Z_]+#\d+\])*")
_GENERIC = {"PERSON": "your child", "ADDRESS_LOCATION": "that address", "CONTACT": "those contact details",
            "PERSONAL_DATE": "that date", "PAYMENT_CARD": "that card"}


def restore_names(text: str, pii_map: dict[str, str]) -> str:
    """The reply to the shopper with their own names back in place of the masking placeholders (the input guard's
    session map). A placeholder the map does not know (a model invented it) becomes a plain word ("your child");
    adjacent ones of the same family ("[PERSON:FIRST_NAME#1] [PERSON:LAST_NAME#1]") are one person."""
    if not text or "[" not in text:
        return text
    def one(m: re.Match) -> str:
        parts = re.findall(r"\[[A-Z_]+:[A-Z_]+#\d+\]", m.group(0))
        if all(p in pii_map for p in parts):
            return " ".join(pii_map[p] for p in parts)
        return _GENERIC.get(m.group(1), "that")
    return _PLACEHOLDER.sub(one, text)
