"""HTML for the visual parts of an answer: product cards, citation pills, the safety notice. Owner: D (T0MYYY).

Pure functions returning strings for `st.html`. Every value from the agent goes through `html.escape`.
"""
from __future__ import annotations

from html import escape
from pathlib import Path
from urllib.parse import quote

from app.components.view import CardView
from voice_commerce.schemas import SafetyDecision

_CSS = Path(__file__).resolve().parents[1] / "styles.css"
_PLACEHOLDER_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' width='160' height='120' viewBox='0 0 160 120'>"
    "<rect width='160' height='120' fill='#f3f4f6'/>"
    "<path d='M58 78l16-20 12 14 8-10 14 16z' fill='#d1d5db'/><circle cx='98' cy='46' r='7' fill='#d1d5db'/></svg>"
)
PLACEHOLDER_IMAGE = "data:image/svg+xml;utf8," + quote(_PLACEHOLDER_SVG, safe="")  # unchanged by html.escape


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def product_card_html(card: CardView) -> str:
    badge_class = "vc-badge vc-conflict" if card.conflict_note else "vc-badge"
    parts = [
        '<div class="vc-card">',
        f'<div class="vc-rank">#{card.rank}</div>',
        f'<img class="vc-card-img" src="{_e(card.image_url or PLACEHOLDER_IMAGE)}" alt="" loading="lazy">',
        '<div class="vc-body">',
        f'<div class="vc-title" title="{_e(card.title)}">{_e(card.title)}</div>',
        f'<div class="vc-brand">{_e(card.brand)}</div>' if card.brand else "",
        (f'<div class="vc-price-row"><span class="vc-price">{_e(card.price_text)}</span>'
         f'<span class="{badge_class}">{_e(card.price_label)}</span></div>'),
        f'<div class="vc-note">{_e(card.conflict_note)}</div>' if card.conflict_note else "",
        f'<div class="vc-unit">{_e(card.unit_price_text)}</div>' if card.unit_price_text else "",
        f'<div class="vc-rating">{_e(card.rating_text)}</div>',
        '<div class="vc-chips">' + "".join(f'<span class="vc-chip">{_e(c)}</span>' for c in card.chips) + "</div>",
        f'<div class="vc-why">{_e(card.why)}</div>' if card.why else "",
        '<div class="vc-foot">'
        + "".join(f'<span class="vc-cite">{_e(c)}</span>' for c in card.citations)
        + (f'<a class="vc-live" href="{_e(card.live_url)}" target="_blank" rel="noopener">Live listing ↗</a>'
           if card.live_url else "")
        + "</div>",
        "</div></div>",
    ]
    return "".join(parts)


def card_row_html(cards: list[CardView]) -> str:
    return '<div class="vc-cards">' + "".join(product_card_html(c) for c in sorted(cards, key=lambda c: c.rank)) + "</div>"


def safety_notice_html(decision: SafetyDecision | None, reply: str) -> str:
    category = (decision.category or "").replace("_", " ") if decision else ""
    title = f"Safety · {category}" if category else "Safety"
    return (
        '<div class="vc-safety"><div class="vc-shield">🛡️</div><div>'
        f'<div class="vc-safety-title">{_e(title)}</div>'
        f'<div class="vc-safety-text">{_e(reply)}</div></div></div>'
    )


def css() -> str:
    return f"<style>{_CSS.read_text(encoding='utf-8')}</style>"
