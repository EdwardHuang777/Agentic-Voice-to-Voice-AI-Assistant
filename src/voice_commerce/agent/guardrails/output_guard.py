"""Output guardrail: last check before the answer reaches the screen and the speaker. Owner: C.

Policy checks only: safety / health / environmental claims and certifications (eco-friendly,
non-toxic, BPA-free, safe for infants, certified...) that the evidence does not back, medical or
chemical-safety advice beyond the product label, child-safety warnings that must be present
(e.g. small parts and a child under 3), leaked secrets/system prompt/PII.
NOT here: prices, budget, citations, general grounding. Those are the critic node's job; don't duplicate them.
`evidence` = the ProductHit / WebResult dicts the answer was built from.
"""
from __future__ import annotations

from typing import Any

from voice_commerce.schemas import SafetyDecision


def check_output(answer_text: str, spoken_summary: str, evidence: list[dict[str, Any]]) -> SafetyDecision:
    # TODO(E)
    return SafetyDecision(stage="output", action="allow", provider="stub")
