"""Reconciliation: which live listing belongs to which catalog product. Owner: C (Leo37257).

INSTRUCTION.md: "Reconcile product matches using SKU, brand, title, or similarity." An ASIN found in a listing's URL
(or written as an ASIN token) is a certain match and is decided in code; everything else is judged by an LLM
(Task 8).
"""
from __future__ import annotations

import re

from voice_commerce.schemas import WebResult

_ASIN_IN_PATH = re.compile(r"/(?:dp|gp/product|product)/([A-Z0-9]{10})(?:[/?#]|$)", re.IGNORECASE)
_ASIN_TOKEN = re.compile(r"(?<![A-Za-z0-9])(B0[A-Z0-9]{8})(?![A-Za-z0-9])")


def extract_asins(web: WebResult) -> set[str]:
    """ASIN identifiers in the listing's URL path, URL, title or snippet (an identifier format, like a SKU)."""
    found = {m.upper() for m in _ASIN_IN_PATH.findall(web.url or "")}
    for text in (web.url or "", web.title or "", web.snippet or ""):
        found.update(m.upper() for m in _ASIN_TOKEN.findall(text))
    return found
