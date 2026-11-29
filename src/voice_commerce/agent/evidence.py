"""Small pure helpers over catalog evidence (age ranges, hard constraints, price display). Owner: C (Leo37257)."""
from __future__ import annotations

import re

_NUM = r"(\d+(?:\.\d+)?)"
_RANGE = re.compile(rf"{_NUM}\s*(months?|mos?|years?|yrs?)?\s*(?:-|to|–)\s*{_NUM}\s*(months?|mos?|years?|yrs?)", re.IGNORECASE)
_SINGLE = re.compile(rf"{_NUM}\s*\+?\s*(months?|mos?|years?|yrs?)", re.IGNORECASE)


def _years(n: float, unit: str | None) -> float:
    return n / 12 if unit and unit.lower().startswith("m") else n


def product_query(brand: str | None, title: str, max_words: int | None = None) -> str:
    """'<brand> <title>' for a live search, without repeating the brand when the title already starts with it
    ('Melissa & Doug Melissa & Doug Safari ...')."""
    words = title.split()[:max_words] if max_words else title.split()
    t = " ".join(words)
    b = (brand or "").strip()
    if b and t.lower().startswith(b.lower()[:12]):
        b = ""
    return f"{b} {t}".strip()


def age_bounds(age_range: str | None) -> tuple[float | None, float | None]:
    """(min_years, max_years) from a manufacturer-recommended age string. Unknown parts are None.
    '3 years and up' -> (3, None); '18 months - 8 years' -> (1.5, 8); '6-12 months' -> (0.5, 1)."""
    s = age_range or ""
    m = _RANGE.search(s)
    if m:
        lo_unit = m.group(2) or m.group(4)
        return _years(float(m.group(1)), lo_unit), _years(float(m.group(3)), m.group(4))
    m = _SINGLE.search(s)
    if m:
        return _years(float(m.group(1)), m.group(2)), None  # a single age is a minimum ("3 years and up", "3+")
    return None, None


def age_ok(age_range: str | None, child_age: float | None) -> bool:
    """True when the child's age is inside the stated range (unknown range or age = no objection)."""
    if child_age is None:
        return True
    lo, hi = age_bounds(age_range)
    return not ((lo is not None and child_age < lo) or (hi is not None and child_age > hi))


def enforce_hard_constraints(hits: list[dict], constraints: dict) -> list[dict]:
    """Budget and age are never negotiable: drop any hit that violates them, whatever the retriever said."""
    mx, mn, age = constraints.get("budget_max"), constraints.get("budget_min"), constraints.get("child_age_years")
    out = []
    for h in hits:
        price = h.get("price")
        if mx is not None and (price is None or price > mx):
            continue
        if mn is not None and price is not None and price < mn:
            continue
        if not age_ok(h.get("age_range"), age):
            continue
        out.append(h)
    return out


def money(x: float | None) -> str:
    return "n/a" if x is None else f"${x:,.2f}"
