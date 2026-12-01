"""Deterministic checks of products against the router's needs. Owner: C (Leo37257). No LLM.

Used by the retriever (to keep products that fail a must need out of the evidence) and by the answerer (to verify its
picks). Both sides are structured: a need's value / number against a product's fields.

    check_must_needs(hit, needs, price=None) -> {need id: met | not_met | unknown | defer}
    judge_needed(needs) -> the must needs only an LLM can judge ("other")
    choking_note(router, hits) -> the fixed choking note or None
"""
from __future__ import annotations

from voice_commerce.agent import replies
from voice_commerce.schemas import Need, ProductHit, RouterOutput

STRUCTURED = frozenset({"price", "age", "rating", "brand", "material", "product_type"})
RANKING = frozenset({"lower_is_better", "higher_is_better", "prefers"})


def norm(s: str | None) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in (s or "").lower().replace("&", " and ")).split())


def _words(*texts: str | None) -> set[str]:
    return set(norm(" ".join(t or "" for t in texts)).split())


def check_must_needs(hit: ProductHit, needs: list[Need], price: float | None = None) -> dict[str, str]:
    """need id -> met / not_met / unknown / defer, for the must needs code can check against the product's fields.
    `price` is the price shown (live when matched); default the catalog price. `defer`: a product type the category
    and title do not show; the needs judge (LLM) decides. Ranking relations ("cheapest") are not requirements."""
    price = hit.price if price is None else price
    out: dict[str, str] = {}
    for n in needs:
        if n.strength != "must" or n.dimension not in STRUCTURED or n.relation in RANKING:
            continue
        status = "unknown"
        if n.dimension in ("brand", "material") and not n.value:
            n = n.model_copy(update={"value": n.quote})   # a brand or material is the user's own word ("wooden" ~ "wood")
        if n.dimension == "price" and n.number is not None and n.relation in ("at_most", "at_least"):
            if price is not None:
                status = "met" if (price <= n.number + 1e-9 if n.relation == "at_most" else price >= n.number - 1e-9) else "not_met"
        elif n.dimension in ("price", "age", "rating") and n.number is None:
            continue                                       # no number to compare: not a checkable requirement
        elif n.dimension == "age" and n.number is not None:
            lo, hi = hit.age_min_years, hit.age_max_years
            if lo is not None or hi is not None:
                ok = (lo is None or n.number >= lo - 1e-9) and (hi is None or n.number <= hi + 1e-9)
                status = "met" if ok else "not_met"
        elif n.dimension == "rating" and n.number is not None:
            if hit.rating is not None:
                status = "met" if hit.rating >= n.number - 1e-9 else "not_met"
        elif n.dimension == "brand" and n.value:
            if hit.brand:
                b, v = _words(hit.brand), _words(n.value)
                status = "met" if v and (v <= b or b <= v) else "not_met"     # whole words: "ty" is not in "lego city"
        elif n.dimension == "material" and n.value:
            if hit.materials:
                has = any(norm(n.value) in norm(m) or norm(m) in norm(n.value) for m in hit.materials)
                status = ("met" if has else "not_met") if n.relation != "must_not_have" else ("not_met" if has else "met")
        elif n.dimension == "product_type":
            words = _words(hit.category, hit.title)
            want = norm(n.value).split()
            status = "met" if want and all(w in words or w.rstrip("s") in words or f"{w}s" in words for w in want) else "defer"
        out[n.id] = status
    return out


def judge_needed(needs: list[Need]) -> list[Need]:
    """Must needs no product field can settle ("no batteries"): the needs judge decides them."""
    return [n for n in needs if n.strength == "must" and n.dimension not in STRUCTURED and n.relation not in RANKING]


def choking_note(r: RouterOutput, hits: list[ProductHit]) -> str | None:
    """A child under 3 and a recommended product graded 3+ -> the fixed choking note."""
    age = next((n.number for n in r.needs if n.dimension == "age" and n.number is not None), None)
    if age is not None and age < 3 and any((h.age_min_years or 0) >= 3 for h in hits):
        return replies.CHOKING_NOTE
    return None
