"""AgentResult -> what the UI shows (cards, table, sources). Owner: D (T0MYYY). No Streamlit import.

Grounding: every value comes from the result or from `ProductHit`s retrieved earlier in the same session (matched
by doc_id). Missing data is shown as missing ("Price unavailable", "No rating"), never filled in.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from voice_commerce.schemas import AgentResult, ProductHit, Recommendation, SafetyDecision

_AVAILABILITY = {"in_stock": "In stock", "out_of_stock": "Out of stock", "limited": "Limited stock"}
_CITATION = re.compile(r"\[(amz-[0-9a-f]+|W\d+)\]")


@dataclass(frozen=True)
class CardView:
    rank: int
    doc_id: str
    title: str
    brand: str | None
    image_url: str | None
    price_text: str
    price_label: str
    conflict_note: str | None
    rating_text: str
    chips: list[str]
    unit_price_text: str | None
    why: str
    citations: list[str]
    live_url: str | None


def evidence_index(results: list[AgentResult]) -> dict[str, ProductHit]:
    """Every ProductHit from rag.search results across the session; later turns overwrite earlier ones."""
    index: dict[str, ProductHit] = {}
    for result in results:
        for call in result.tool_calls:
            if call.tool != "rag.search" or not call.result:
                continue
            for raw in call.result.get("results") or []:
                try:
                    hit = ProductHit.model_validate(raw)
                except ValueError:
                    continue
                index[hit.doc_id] = hit
    return index


def blocking_decision(result: AgentResult) -> SafetyDecision | None:
    return next((d for d in result.safety if d.stage == "input" and d.action == "block"), None)


def turn_kind(result: AgentResult) -> Literal["cards", "blocked", "text"]:
    if blocking_decision(result):
        return "blocked"
    return "cards" if result.recommendations else "text"


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _price_label(rec: Recommendation) -> str:
    if rec.price_source == "catalog":
        return "2020 catalog"
    if rec.price_source == "catalog+live" and rec.catalog_price is not None and rec.catalog_price != rec.price:
        return f"live · was {_money(rec.catalog_price)}"
    return "live"


def _rating_text(rec: Recommendation, hit: ProductHit | None) -> str:
    rating = rec.rating if rec.rating is not None else (hit.rating if hit else None)
    if rating is None:
        return "No rating"
    count = hit.rating_count if hit and hit.rating == rating else None   # never pair a count with another score
    return f"★ {rating:.1f} · {count:,} ratings" if count else f"★ {rating:.1f}"


def _image_url(hit: ProductHit | None) -> str | None:
    if not hit or not hit.image_url:
        return None
    first = next((part.strip() for part in hit.image_url.split("|") if part.strip()), "")
    return first if first.startswith("http") else None


def _unit_price(rec: Recommendation) -> str | None:
    parts = []
    if rec.price_per_oz is not None:
        parts.append(f"${rec.price_per_oz:.2f} / oz")
    if rec.price_per_piece is not None:
        parts.append(f"${rec.price_per_piece:.2f} / piece")
    return " · ".join(parts) or None


def _availability(rec: Recommendation) -> str:
    return _AVAILABILITY.get(rec.availability or "", "Stock unknown")


def card_views(result: AgentResult, index: dict[str, ProductHit]) -> list[CardView]:
    cards = []
    for rec in sorted(result.recommendations, key=lambda r: r.rank):
        hit = index.get(rec.doc_id)
        chips = [*rec.materials, *([rec.age_range] if rec.age_range else []), _availability(rec)]
        cards.append(CardView(
            rank=rec.rank, doc_id=rec.doc_id, title=rec.title, brand=rec.brand, image_url=_image_url(hit),
            price_text=_money(rec.price) if rec.price is not None else "Price unavailable",
            price_label=_price_label(rec), conflict_note=rec.conflict_note, rating_text=_rating_text(rec, hit),
            chips=chips, unit_price_text=_unit_price(rec), why=rec.why, citations=list(rec.citations),
            live_url=rec.live_url))
    return cards


def md_text(text: str) -> str:
    """Escape `$` so Streamlit markdown shows prices instead of rendering `$12 ... $25` as math."""
    return text.replace("$", "\\$")


def answer_markdown(answer_text: str) -> str:
    """Citation tokens become Streamlit badges (private doc ids grey, live web sources blue); `$` escaped."""
    def badge(m: re.Match) -> str:
        token = m.group(1)
        return f":blue-badge[{token}]" if token.startswith("W") else f":gray-badge[{token}]"
    return _CITATION.sub(badge, md_text(answer_text))


def table_rows(result: AgentResult, index: dict[str, ProductHit]) -> list[dict]:
    rows = []
    for rec, card in zip(sorted(result.recommendations, key=lambda r: r.rank), card_views(result, index)):
        rows.append({
            "Image": card.image_url, "Product": rec.title,
            "Price": card.price_text, "Price source": card.price_label, "Unit price": card.unit_price_text or "",
            "Rating": card.rating_text, "Materials": ", ".join(rec.materials), "Age": rec.age_range or "",
            "Availability": _availability(rec),
            "Source": "Private" if rec.price_source == "catalog" else "Private + Live",
            "Citations": " ".join(rec.citations),
        })
    return rows


def _web_snippet(result: AgentResult, url: str | None) -> str:
    for call in result.tool_calls:
        if call.tool == "web.search" and call.result and url:
            for raw in call.result.get("results") or []:
                if raw.get("url") == url:
                    return raw.get("snippet") or ""
    return ""


def source_rows(result: AgentResult, index: dict[str, ProductHit]) -> list[dict]:
    rows = []
    for c in result.citations:
        hit = index.get(c.doc_id or c.cite_id) if c.kind == "private" else None
        rows.append({
            "cite_id": c.cite_id, "kind": c.kind, "title": c.title, "url": c.url,
            "domain": urlparse(c.url).netloc if c.url else "",
            "snippet": (hit.features_snippet if hit else "") if c.kind == "private" else _web_snippet(result, c.url),
        })
    return rows


def should_process_audio(data: bytes | None, last_digest: str | None) -> tuple[bool, str | None]:
    """Streamlit keeps a recording in the widget across reruns: only a new, non-empty one is processed."""
    if not data:
        return False, None   # widget cleared: the same clip may be sent again later
    digest = hashlib.sha256(data).hexdigest()
    return digest != last_digest, digest
