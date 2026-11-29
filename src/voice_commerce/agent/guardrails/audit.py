"""One audit line per SafetyDecision in logs/guardrails.jsonl."""
from __future__ import annotations

from typing import Any

from voice_commerce.logging_utils import append_jsonl
from voice_commerce.schemas import SafetyDecision


def log_decision(decision: SafetyDecision, extra: dict[str, Any] | None = None) -> None:
    append_jsonl("guardrails", {**decision.model_dump(mode="json"), **(extra or {})})
