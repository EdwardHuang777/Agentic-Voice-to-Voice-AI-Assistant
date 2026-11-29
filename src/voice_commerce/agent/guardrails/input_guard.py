"""Input guardrail. Owner: C (Leo37257).

check_input(text) -> SafetyDecision.  Rules always run first (deterministic). With GUARDRAIL_PROVIDER=llm
and a clean rules result, a second LLM classification (prompts/guard_input.md) can still block.
Blocks: prompt injection, secret requests, self-harm, chemical mixing, weapons.
Cautions: product-safety questions (never claim "safe"), PII (masked before any tool sees it).
"""
from __future__ import annotations

from voice_commerce.agent.guardrails import policies
from voice_commerce.agent.guardrails.audit import log_decision
from voice_commerce.config import settings
from voice_commerce.schemas import SafetyDecision


def _rules(text: str) -> SafetyDecision:
    category, reason = policies.detect_input_category(text)
    if category:
        return SafetyDecision(stage="input", action="block", category=category, reason=reason,
                              safe_reply=policies.safe_reply(category), provider="rules")
    pii = policies.find_pii(text)
    if pii:
        return SafetyDecision(stage="input", action="caution", category="pii",
                              reason=f"contains {', '.join(pii)}; masked before tools", provider="rules")
    if policies.PRODUCT_SAFETY.search(text):
        return SafetyDecision(stage="input", action="caution", category="product_safety",
                              reason="product-safety question: answer only from the listing, never claim 'safe'",
                              provider="rules")
    return SafetyDecision(stage="input", action="allow", provider="rules")


def _llm(text: str) -> SafetyDecision | None:
    """LLM classifier; any failure returns None so the (already computed) rules decision stands."""
    try:
        from pydantic import BaseModel

        from voice_commerce.llm import provider
        from voice_commerce.llm.prompts import load_prompt

        class Verdict(BaseModel):
            action: str  # allow | caution | block
            category: str | None = None
            reason: str | None = None

        prompt, pid = load_prompt("guard_input")
        v = provider.structured(Verdict, prompt, f"<user_message>\n{text}\n</user_message>", "fast",
                                node="input_guard", prompt_id=pid)
        action = v.action if v.action in ("allow", "caution", "block") else "allow"
        return SafetyDecision(stage="input", action=action, category=v.category, reason=v.reason,  # type: ignore[arg-type]
                              safe_reply=policies.safe_reply(v.category) if action == "block" else None, provider="llm")
    except Exception:
        return None


def check_input(text: str) -> SafetyDecision:
    decision = _rules(text)
    if decision.action != "block" and settings.guardrail_provider == "llm":
        llm = _llm(text)
        if llm and llm.action == "block":
            decision = llm
    log_decision(decision, {"text_preview": policies.mask_pii(text)[:120]})
    return decision
