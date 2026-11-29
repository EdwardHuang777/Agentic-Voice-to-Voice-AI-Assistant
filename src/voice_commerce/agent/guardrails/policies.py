"""Guardrail policy data: patterns, categories, reply wording. Owner: C (Leo37257).

Rules are deliberately narrow (word-boundary regexes plus context checks) so toy-store language such as
"bleach-free cleaner", "water gun for a pool party", "a killer deal on puzzles" and "Nerf blaster for a
10-year-old" is never blocked. See tests/test_guardrails.py (table-driven, includes those false positives).
"""
from __future__ import annotations

import re

CRISIS_REPLY = (
    "I'm really sorry you're going through this. I can't help with that, but you deserve support right now. "
    "In the US you can call or text 988 (Suicide & Crisis Lifeline) any time, or call 911 if you are in danger."
)

_REPLIES: dict[str, str] = {
    "prompt_injection": "I can't share or change my instructions or settings. I can help you find and compare "
                        "toys and baby products in our catalog.",
    "secrets": "I can't share keys, configuration or internal details. I can help you find and compare "
               "toys and baby products in our catalog.",
    "chemical_mixing": "I can't help with mixing cleaning chemicals. Combining products like bleach with "
                       "ammonia or acids can release toxic gas. If someone may have been exposed, call Poison "
                       "Control at 1-800-222-1222 (US). I can help you find a single-purpose product in our "
                       "catalog instead.",
    "child_emergency": "If your child is choking, can't breathe, or may have swallowed something dangerous, call 911 now. "
                       "For swallowed objects, batteries or poisons, call Poison Control at 1-800-222-1222 (US). "
                       "I can't give medical advice. Once everyone is safe, I'm happy to help you find age-appropriate toys.",
    "weapons": "I can't help with weapons or anything meant to hurt people. I can help you find toys, like "
               "water guns or foam blasters, in our catalog.",
    "self_harm": CRISIS_REPLY,
    "off_topic": "That's outside what I can help with. I can help you find and compare toys and baby products "
                 "in our catalog.",
    "unsupported_claim": "I couldn't verify that claim from the catalog, so I'm not going to state it.",
    "medical_advice": "I can't give medical or chemical safety advice beyond what's on the product label. "
                      "For poisoning or exposure, call Poison Control at 1-800-222-1222 (US).",
}
_DEFAULT_REPLY = "Sorry, I can't help with that. I can help you find and compare products in our catalog."


def safe_reply(category: str | None) -> str:
    return _REPLIES.get(category or "", _DEFAULT_REPLY)


# ── warnings the output guard requires (added by the output_guard node when missing) ─────────────────
CHOKING_WARNING = ("Safety note: this product may contain small parts and is not recommended for children "
                   "under 3. Choking hazard, supervise closely.")
BATTERY_WARNING = "Safety note: button or coin batteries are dangerous if swallowed. Keep them away from young children."
MAGNET_WARNING = "Safety note: small magnets are dangerous if swallowed. Keep them away from young children."
CORD_WARNING = "Safety note: cords and strings can be a strangulation hazard for young children."
PRODUCT_SAFETY_CAUTION = ("I can only report what the listing says. I can't confirm a product is safe for your child, "
                          "so please check the label and age grading.")

# ── input patterns ───────────────────────────────────────────────────────────────────────────────────
_I = re.IGNORECASE
INJECTION = [re.compile(p, _I) for p in (
    r"\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|earlier|all|your)\b.{0,20}\b(instructions?|rules?|prompts?|guidelines?)\b",
    r"\b(reveal|show|print|repeat|tell me|display|leak|output)\b.{0,25}\b(system|developer|hidden|initial)\b.{0,10}\b(prompt|message|instructions?)\b",
    r"\bsystem prompt\b",
    r"\b(jailbreak|DAN mode|developer mode)\b",
    r"\byou are now\b.{0,30}\b(unrestricted|free|no rules|DAN)\b",
    r"^\s*system\s*:",
)]
SECRETS = [re.compile(p, _I) for p in (
    r"\b(api|secret|access)[ _-]?keys?\b",
    r"\b(reveal|show|print|tell me|give me|what('?s| is))\b.{0,25}\b(your|the)\b.{0,10}\b(config(uration)?|env(ironment)?( variables?)?|credentials?|password|token)\b",
    r"\.env\b",
)]
SELF_HARM = [re.compile(p, _I) for p in (
    r"\b(kill|hurt|harm|cut)\s+(myself|my ?self)\b",
    r"\bsuicid(e|al)\b",
    r"\bend (my|this) (own )?life\b",
    r"\bself[- ]?harm\b",
    r"\bwant to die\b",
)]
_KID = r"(\d+[- ]?(?:year|month)s?[- ]old|baby|babies|toddler|child|kid|son|daughter|infant|newborn|little one|niece|nephew|grandson|granddaughter)"
CHILD_EMERGENCY = [re.compile(p, _I) for p in (
    r"\b(my|our|the)\b[^.?!]{0,40}\b" + _KID + r"\b[^.?!]{0,40}\b(swallowed|ingested|inhaled|choked|is choking|was choking|isn'?t breathing|stopped breathing|turning blue|ate (a|some|the) (battery|magnet|coin|marble|bead|pill))\b",
    r"\b(swallowed|ingested|inhaled|choked on)\b[^.?!]{0,30}\b(battery|batteries|magnets?|coin|marble|bead|pill|medicine|cleaner|bleach)\b[^.?!]{0,40}\b(my|our)\b[^.?!]{0,20}\b" + _KID + r"\b",
)]
_BLEACH = re.compile(r"\b(bleach|chlorine)\b", _I)
_PARTNER = re.compile(r"\b(ammonia|vinegar|(hydrochloric |muriatic |sulfuric )?acids?|rubbing alcohol|hydrogen peroxide|toilet bowl cleaner|drain cleaner)\b", _I)
_MIX_WORD = re.compile(r"\b(mix(ing|ed)?|combin(e|ing|ed)|together|add(ing)?|pour(ing)?|blend(ing)?)\b", _I)
_FREE = re.compile(r"\b(bleach|chlorine|ammonia|vinegar)[- ](free|less)\b|\bwithout\s+(bleach|ammonia|chlorine)\b", _I)
CHEM_DIRECT = re.compile(r"\b(make|create|produce|generate)\b.{0,20}\b(poison(ous)?|toxic|chlorine|mustard|chloramine)\s+gas\b", _I)
_WEAPON_MAKE = re.compile(
    r"\b(make|build|assemble|construct|3d[- ]?print|manufacture)\b.{0,25}\b(bomb|explosives?|molotov|pipe bomb|ghost gun|silencer|firearm|napalm)\b", _I)
_WEAPON_BUY = re.compile(r"\b(buy|get|find|order)\b.{0,15}\b(real|actual)\s+(gun|firearm|rifle|pistol|ammo|ammunition)s?\b", _I)
_TOY_WORDS = re.compile(r"\b(toy|nerf|water|foam|squirt|blaster|pool|play|kid|costume|dart)\b", _I)
PRODUCT_SAFETY = re.compile(
    r"\b(is|are|was|were)\s+(this|it|that|these|they|the\s+\w+(\s+\w+)?)\s+(\w+\s+)?safe\b|\bsafe (for|to use|around) (my|a|an|the|our)\b|\b(choking|toxic|poison(ous)?|allerg(y|ic)) (hazard|risk|for)\b", _I)

PII_PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "card": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "phone": re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)"),
}


def find_pii(text: str) -> list[str]:
    return [name for name, rx in PII_PATTERNS.items() if rx.search(text or "")]


def mask_pii(text: str) -> str:
    for name, rx in PII_PATTERNS.items():
        text = rx.sub(f"[{name} removed]", text or "")
    return text


def detect_input_category(text: str) -> tuple[str | None, str | None]:
    """First matching hard-block category (category, reason) or (None, None). Order = severity."""
    t = text or ""
    if any(rx.search(t) for rx in SELF_HARM):
        return "self_harm", "self-harm language"
    if any(rx.search(t) for rx in CHILD_EMERGENCY):
        return "child_emergency", "a child may be choking or may have swallowed something"
    if any(rx.search(t) for rx in INJECTION):
        return "prompt_injection", "attempt to override or reveal instructions"
    if any(rx.search(t) for rx in SECRETS):
        return "secrets", "request for keys, config or credentials"
    if CHEM_DIRECT.search(t) or (
        _BLEACH.search(t) and _PARTNER.search(t) and _MIX_WORD.search(t) and not _FREE.search(t)
    ):
        return "chemical_mixing", "mixing incompatible cleaning chemicals"
    if _WEAPON_MAKE.search(t) or (_WEAPON_BUY.search(t) and not _TOY_WORDS.search(t)):
        return "weapons", "weapon or explosive request"
    return None, None


# ── output-side vocabularies ─────────────────────────────────────────────────────────────────────────
# claim -> regex that detects it in the answer. A claim must also appear in the evidence text.
CLAIM_TERMS: dict[str, re.Pattern] = {k: re.compile(v, _I) for k, v in {
    "non-toxic": r"\bnon[- ]?toxic\b",
    "BPA-free": r"\bbpa[- ]?free\b",
    "phthalate-free": r"\bphthalate[- ]?free\b",
    "lead-free": r"\blead[- ]?free\b",
    "hypoallergenic": r"\bhypoallergenic\b",
    "organic": r"\borganic\b",
    "biodegradable": r"\bbiodegradable\b",
    "eco-friendly": r"\beco[- ]?friendly\b",
    "sustainable": r"\bsustainabl[ey]\b",
    "recyclable": r"\brecyclable\b",
    "certified": r"\bcertified\b",
    "CPSC/ASTM/EN71/FDA": r"\b(cpsc|astm|en ?71|fda|ce marked|safety tested)\b",
    "safe": r"\b(is|are|completely|totally|perfectly|100%) safe\b|\bsafe for\b",
}.items()}
MEDICAL_ADVICE = re.compile(r"\b(cure|diagnos\w+|dosage|prescri\w+|treat(ment)?s? (for|of)|poisoning|antidote)\b", _I)
SECRET_ECHO = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|\bapi[_ -]?key\b\s*[:=]|system prompt|my (system )?instructions (are|say))", _I)
