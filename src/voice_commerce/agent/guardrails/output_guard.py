"""Output guardrail (policy only; the critic owns grounding, prices, budget and ratings). Owner: C (Leo37257).

check_output(answer_text, spoken_summary, evidence) -> SafetyDecision
  `evidence` = list of dicts: ProductHit / WebResult dumps, plus optionally {"child_age_years": <float>}.
  block   : secrets / system prompt echoed; medical or chemical advice beyond the label; safety, health,
            eco or certification claims that the evidence does not contain (-> the graph revises once)
  caution : child under 3 with a product graded 3+, or button batteries / magnets / cords in the evidence
            (`required_warnings` lists the notes the output_guard node must append).
"""
from __future__ import annotations

import json
import re
from typing import Any

from voice_commerce.agent.guardrails import policies
from voice_commerce.agent.guardrails.audit import log_decision
from voice_commerce.schemas import SafetyDecision

_AGE = re.compile(r"(\d+(?:\.\d+)?)\s*(month|mo\b|year|yr|y\b|\+)?", re.IGNORECASE)


def min_age_years(age_range: str | None) -> float | None:
    """'3 years and up' -> 3.0, '18 months - 8 years' -> 1.5, '6-12 months' -> 0.5."""
    m = _AGE.search(age_range or "")
    if not m:
        return None
    n = float(m.group(1))
    tail = (age_range or "")[m.end(1):].lower()
    if tail.lstrip().startswith(("month", "mo")) or (re.match(r"\s*-\s*\d+\s*month", tail) and "year" not in tail.split("-")[0]):
        return n / 12
    return n


def _blob(evidence: list[dict[str, Any]]) -> str:
    return re.sub(r"[\s-]+", "", json.dumps(evidence, default=str).lower())


def unsupported_claims(text: str, evidence: list[dict[str, Any]]) -> list[str]:
    blob = _blob(evidence)
    out = []
    for name, rx in policies.CLAIM_TERMS.items():
        m = rx.search(text)
        if m and re.sub(r"[\s-]+", "", m.group(0).lower()) not in blob:
            # 'safe for ...' is also fine as a quote of the listing's own wording
            if name == "safe" and "safe" in blob:
                continue
            out.append(name)
    return out


def required_warnings(answer_text: str, evidence: list[dict[str, Any]]) -> list[str]:
    warnings = []
    age = next((e["child_age_years"] for e in evidence if e.get("child_age_years") is not None), None)
    if age is not None and age < 3:
        graded_3_plus = any((min_age_years(e.get("age_range")) or 0) >= 3 for e in evidence if e.get("age_range"))
        if graded_3_plus and not re.search(r"small parts|choking", answer_text, re.IGNORECASE):
            warnings.append(policies.CHOKING_WARNING)
    blob = json.dumps(evidence, default=str).lower()
    for pattern, warning in (
        (r"button (cell|battery|batteries)|coin (cell|battery)", policies.BATTERY_WARNING),
        (r"magnet", policies.MAGNET_WARNING),
        (r"\bcords?\b|\bstrings?\b|\bstraps?\b", policies.CORD_WARNING),
    ):
        if re.search(pattern, blob) and warning not in warnings and not re.search(
                r"battery" if "battery" in pattern else r"magnet" if "magnet" in pattern else r"cord|string|strangul",
                answer_text, re.IGNORECASE):
            warnings.append(warning)
    return warnings


def check_output(answer_text: str, spoken_summary: str, evidence: list[dict[str, Any]]) -> SafetyDecision:
    text = f"{answer_text}\n{spoken_summary}"
    if policies.SECRET_ECHO.search(text):
        d = SafetyDecision(stage="output", action="block", category="secrets",
                           reason="answer echoes a secret or the system prompt", safe_reply=policies.safe_reply("secrets"), provider="rules")
    elif policies.MEDICAL_ADVICE.search(text):
        d = SafetyDecision(stage="output", action="block", category="medical_advice",
                           reason="medical or chemical advice beyond the label", safe_reply=policies.safe_reply("medical_advice"), provider="rules")
    else:
        bad = unsupported_claims(text, evidence)
        if bad:
            d = SafetyDecision(stage="output", action="block", category="unsupported_claim",
                               reason="not in the evidence: " + ", ".join(bad), safe_reply=policies.safe_reply("unsupported_claim"), provider="rules")
        else:
            warns = required_warnings(answer_text, evidence)
            d = (SafetyDecision(stage="output", action="caution", category="child_safety",
                                reason="warning required: " + " | ".join(warns), provider="rules")
                 if warns else SafetyDecision(stage="output", action="allow", provider="rules"))
    log_decision(d)
    return d
