"""Policy data shared by the guards. Owner: E.

Keyword/regex lists and domain policy: unsafe-request patterns, claim words that need evidence,
age/choking-hazard rules (small parts and children under 3), blocked/allowed web domains, and the
canned safe replies. C's graph uses `safe_reply()` whenever a turn is blocked (by a guard or by the
router's safety flag), so all user-facing safety wording comes from here.
"""
from __future__ import annotations


def safe_reply(category: str | None) -> str:
    # TODO(E): category-specific replies (chemical_mixing, self_harm, prompt_injection, off_topic, ...)
    return "Sorry, I can't help with that. I can help you find and compare products in our catalog."
