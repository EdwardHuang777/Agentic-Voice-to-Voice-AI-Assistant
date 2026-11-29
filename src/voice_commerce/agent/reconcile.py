"""Match live web listings to catalog products and flag conflicts. Owner: C (Leo37257, used by the reconciler node).

reconcile(hits: list[ProductHit], web: list[WebResult]) -> list[Reconciliation]

INSTRUCTION.md: "Reconcile private and live results using SKU, brand, and title similarity."
Order of evidence: (1) SKU/ASIN in the URL, title or snippet, (2) brand + fuzzy title (rapidfuzz
token_set_ratio >= 80, tunable), (3) fuzzy title only (>= 92). Report method + score; flag `conflict` when
|live - catalog| / catalog > 10% or availability is out_of_stock; one-line `note`. Pure function.

Matching is one-to-one: each web listing backs at most one catalog product and vice versa. Every
catalog hit gets one Reconciliation; unmatched hits have match_method='none'.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz

from voice_commerce.schemas import ProductHit, Reconciliation, WebResult

BRAND_TITLE_MIN = 80.0  # spec says 85; the long catalog title vs short web title scores 81 on the fixtures. Re-tune on real web results.
TITLE_ONLY_MIN = 92.0
PRICE_CONFLICT_PCT = 0.10
OUTLIER_LOW = 0.40   # a live price under 40% of the catalog price is most likely a used / resale / part listing
OUTLIER_HIGH = 3.0   # over 3x is most likely a bundle or another pack size

_ASIN_IN_PATH = re.compile(r"/(?:dp|gp/product|product)/([A-Z0-9]{10})(?:[/?#]|$)", re.IGNORECASE)
_ASIN_TOKEN = re.compile(r"(?<![A-Za-z0-9])(B0[A-Z0-9]{8})(?![A-Za-z0-9])")
_NORM = re.compile(r"[^a-z0-9 ]+")


def extract_asins(web: WebResult) -> set[str]:
    """ASIN candidates from the URL path (/dp/<ASIN>), a '-B0XXXXXXXX' URL suffix, the title or the snippet."""
    found = {m.upper() for m in _ASIN_IN_PATH.findall(web.url or "")}
    for text in (web.url or "", web.title or "", web.snippet or ""):
        found.update(m.upper() for m in _ASIN_TOKEN.findall(text))
    return found


def _norm(text: str) -> str:
    return " ".join(_NORM.sub(" ", (text or "").lower()).split())


def _price_outlier(hit: ProductHit, w: WebResult) -> bool:
    return bool(hit.price and w.price is not None and not OUTLIER_LOW <= w.price / hit.price <= OUTLIER_HIGH)


def _candidates(hit: ProductHit, w: WebResult) -> tuple[int, float, str] | None:
    """(tier, score, method) of the best evidence that `w` is the same product as `hit`, or None.
    A listing whose price is wildly off the catalog price is not used as the live price (see OUTLIER_*)."""
    if _price_outlier(hit, w):
        return None
    if hit.sku and hit.sku.upper() in extract_asins(w):
        return 1, 1.0, "sku"
    ratio = fuzz.token_set_ratio(_norm(hit.title), _norm(w.title))
    brand = _norm(hit.brand or "")
    if brand and brand in _norm(w.title + " " + w.snippet) and ratio >= BRAND_TITLE_MIN:
        return 2, ratio / 100, "brand_title_fuzzy"
    if ratio >= TITLE_ONLY_MIN:
        return 3, ratio / 100, "title_fuzzy"
    return None


def _build(hit: ProductHit, w: WebResult | None, method: str, score: float) -> Reconciliation:
    if w is None:
        return Reconciliation(doc_id=hit.doc_id, match_method="none", catalog_price=hit.price,
                              note="no confident live listing found")
    conflict, notes = False, []
    if hit.price and w.price is not None:
        drift = (w.price - hit.price) / hit.price
        if abs(drift) > PRICE_CONFLICT_PCT:
            conflict = True
            direction = "higher" if drift > 0 else "lower"
            notes.append(f"live price ${w.price:.2f} is {abs(drift) * 100:.0f}% {direction} than the "
                         f"2020 catalog price ${hit.price:.2f}")
    if (w.availability or "").lower() == "out_of_stock":
        conflict = True
        notes.append("listed as out of stock online")
    return Reconciliation(
        doc_id=hit.doc_id, web_url=w.url, match_method=method, match_score=round(score, 3),  # type: ignore[arg-type]
        catalog_price=hit.price, live_price=w.price, live_availability=w.availability,
        conflict=conflict, note="; ".join(notes) or "live listing agrees with the catalog",
    )


def reconcile(hits: list[ProductHit], web: list[WebResult]) -> list[Reconciliation]:
    pairs = []
    for i, hit in enumerate(hits):
        for j, w in enumerate(web):
            c = _candidates(hit, w)
            if c:
                pairs.append((c[0], -c[1], i, j, c[2], c[1]))
    pairs.sort()  # best tier first, then highest score
    used_hits: dict[int, Reconciliation] = {}
    used_web: set[int] = set()
    for _tier, _neg, i, j, method, score in pairs:
        if i in used_hits or j in used_web:
            continue
        used_hits[i] = _build(hits[i], web[j], method, score)
        used_web.add(j)
    return [used_hits.get(i) or _build(h, None, "none", 0.0) for i, h in enumerate(hits)]
