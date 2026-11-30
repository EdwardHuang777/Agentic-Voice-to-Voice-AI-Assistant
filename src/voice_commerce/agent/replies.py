"""Fixed sentences the agent shows or speaks. Owner: C (Leo37257).

These are replies, not prompts: they are written once and reviewed, so they need no runtime safety check.
Everything an LLM writes for the user goes through the output guard instead.
"""
from __future__ import annotations

from voice_commerce.schemas import Need

CHITCHAT = ("Hi! I can help you find and compare toys and baby products in our catalog. "
            "What are you looking for, and for what age and budget?")
OUT_OF_SCOPE = ("That isn't something our catalog covers. We carry kids' toys and baby products, mostly from a 2020 "
                "snapshot. I can help you find one of those, and I won't guess at things we don't carry.")
APOLOGY = "Sorry, something went wrong on my side. Please try again."
WITHHELD = "[message withheld]"   # stored instead of the message when the turn ends before PII masking finished
CATALOG_UNAVAILABLE = "I couldn't search the catalog right now. Please try again in a moment."
GUARD_UNAVAILABLE = "The safety check isn't available right now, so I can't answer. Please try again in a moment."
SAFE_REPLY = "Sorry, I can't help with that. I can help you find and compare toys and baby products in our catalog."

CHOKING_NOTE = ("Safety note: this product may contain small parts and is not recommended for children under 3. "
                "Choking hazard, supervise closely.")
BATTERY_NOTE = "Safety note: button or coin batteries are dangerous if swallowed. Keep them away from young children."
MAGNET_NOTE = "Safety note: small magnets are dangerous if swallowed. Keep them away from young children."
CORD_NOTE = "Safety note: cords and strings can be a strangulation hazard for young children."
HAZARD_NOTES = {"magnets": MAGNET_NOTE, "button_batteries": BATTERY_NOTE, "cords": CORD_NOTE}


def _scope(needs: list[Need]) -> str:
    bits = []
    for n in needs:
        if n.strength != "must" or n.number is None:
            continue
        if n.dimension == "price" and n.relation == "at_most":
            bits.append(f"under ${n.number:g}")
        elif n.dimension == "age":
            bits.append(f"for a {n.number:g}-year-old")
    return (" " + " ".join(bits)) if bits else ""


def neutral_lead(n_recs: int, needs: list[Need], task: str = "find_products") -> str:
    """The plain sentence used when the answer text could not be written or verified (critic fallback D)."""
    if n_recs == 0:
        return "I couldn't find a good match in our catalog."
    if task in ("product_question", "compare_products"):
        return "Here is what I found about these products. The details are on the cards."
    return (f"Here {'is' if n_recs == 1 else 'are'} {n_recs} option{'' if n_recs == 1 else 's'}{_scope(needs)}. "
            "The details are on the cards.")


def none_confirmed(needs: list[Need]) -> str:
    """Every pick was removed because a must-satisfy need could not be confirmed."""
    what = "; ".join(n.quote for n in needs) or "your requirements"
    return f"I couldn't confirm that any of the products I found meets: {what}. I won't guess."


NOT_CARRIED = ("I couldn't find anything in our catalog that matches that. Our catalog is mostly kids' toys and baby products "
               "from a 2020 snapshot, so some things simply aren't in it. I won't guess.")


def no_match(needs: list[Need]) -> str:
    """Nothing usable was found (after one relaxed retry): say what was kept."""
    return (f"I couldn't find a match in our catalog{_scope(needs)}. Our catalog is mostly kids' toys and baby products "
            "from a 2020 snapshot, so some things simply aren't in it. I won't guess.")
