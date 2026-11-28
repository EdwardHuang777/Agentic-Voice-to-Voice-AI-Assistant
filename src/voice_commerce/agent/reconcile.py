"""Match live web listings to catalog products and flag conflicts. Owner: C (used by the reconciler node).

reconcile(hits: list[ProductHit], web: list[WebResult]) -> list[Reconciliation]

INSTRUCTION.md: "Reconcile private and live results using SKU, brand, and title similarity."
Order of evidence: (1) SKU/ASIN in the URL or snippet, (2) brand + fuzzy title (rapidfuzz
token_set_ratio), (3) fuzzy title only. Report method + score; flag `conflict` when
|live - catalog| / catalog > 10% or availability is out_of_stock; one-line `note`. Pure function.
"""
from __future__ import annotations

from voice_commerce.schemas import ProductHit, Reconciliation, WebResult


def reconcile(hits: list[ProductHit], web: list[WebResult]) -> list[Reconciliation]:
    # TODO(C)
    return []
