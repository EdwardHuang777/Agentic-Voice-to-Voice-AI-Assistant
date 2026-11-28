"""Match live web listings to catalog products and flag conflicts. Owner: B.

B owns ALL matching logic. C's reconciler node only calls `reconcile()` and decides which price to
display. It contains no matching code of its own.

Order of evidence: (1) SKU/ASIN found in the URL or snippet, (2) brand + fuzzy title
(rapidfuzz token_set_ratio), (3) fuzzy title only. Report the match method and score. Flag
`conflict` when |live - catalog| / catalog exceeds a threshold (start at 10%) or availability is
out_of_stock, and write a one-line `note`. Never merge two products below the match threshold.
"""
from __future__ import annotations

from voice_commerce.schemas import ProductHit, Reconciliation, WebResult


def reconcile(hits: list[ProductHit], web: list[WebResult]) -> list[Reconciliation]:
    # TODO(B): real matching. Returning no matches is a safe no-op so C can wire the node now.
    return []
