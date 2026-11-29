"""HTML for the visual parts of an answer: product cards, comparison table, sources line, safety notice.
Owner: D (T0MYYY). Pure functions returning strings for `st.html`; every value from the agent is escaped.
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
    """Image, title, price, rating and one meta line, like a shopping card in ChatGPT. Ids and reasons live in the
    answer text and the comparison table, not on the card."""
    title = _e(card.title)
    if card.live_url:
        title = f'<a href="{_e(card.live_url)}" target="_blank" rel="noopener">{title}</a>'
    badge_class = "vc-badge vc-conflict" if card.conflict_note else "vc-badge"
    note = f' title="{_e(card.conflict_note)}"' if card.conflict_note else ""
    meta = " · ".join(_e(c) for c in card.chips)
    return (
        '<div class="vc-card">'
        f'<img class="vc-card-img" src="{_e(card.image_url or PLACEHOLDER_IMAGE)}" alt="" loading="lazy">'
        '<div class="vc-body">'
        f'<div class="vc-title">{title}</div>'
        + (f'<div class="vc-brand">{_e(card.brand)}</div>' if card.brand else "")
        + f'<div class="vc-price-row"><span class="vc-price">{_e(card.price_text)}</span>'
        f'<span class="{badge_class}"{note}>{_e(card.price_label)}</span></div>'
        f'<div class="vc-rating">{_e(card.rating_text)}</div>'
        f'<div class="vc-meta">{meta}</div>'
        + _highlights(card)
        + "</div></div>"
    )


def _highlights(card: CardView) -> str:
    if not card.highlights:
        return ""
    return '<ul class="vc-hl">' + "".join(f"<li>{_e(h)}</li>" for h in card.highlights) + "</ul>"


def single_card_html(card: CardView) -> str:
    """One product as a horizontal card (image left), for answers like "Which one is cheapest?"."""
    title = _e(card.title)
    if card.live_url:
        title = f'<a href="{_e(card.live_url)}" target="_blank" rel="noopener">{title}</a>'
    badge_class = "vc-badge vc-conflict" if card.conflict_note else "vc-badge"
    return (
        '<div class="vc-hcard">'
        f'<img src="{_e(card.image_url or PLACEHOLDER_IMAGE)}" alt="" loading="lazy">'
        '<div class="vc-body">'
        f'<div class="vc-title">{title}</div>'
        + (f'<div class="vc-brand">{_e(card.brand)}</div>' if card.brand else "")
        + f'<div class="vc-price-row"><span class="vc-price">{_e(card.price_text)}</span>'
        f'<span class="{badge_class}">{_e(card.price_label)}</span></div>'
        f'<div class="vc-rating">{_e(card.rating_text)}</div>'
        f'<div class="vc-meta">{" · ".join(_e(c) for c in card.chips)}</div>'
        + _highlights(card)
        + "</div></div>"
    )


def caveats_html(caveats: list[str]) -> str:
    """The agent's caveats (price conflicts, relaxed preferences, unavailable live data, child-safety notes)."""
    return "".join(f'<div class="vc-caveat"><span>⚠️</span><div>{_e(c)}</div></div>' for c in caveats)


def follow_up_html(text: str) -> str:
    return f'<div class="vc-follow">{_e(text)}</div>'


_STAGE_TEXT = {"asr": "Transcribing", "agent": "Searching and writing the answer", "tts": "Preparing the spoken answer"}


def progress_html(stage: str) -> str:
    """The muted line shown while a turn runs, one per pipeline stage (`on_stage`)."""
    return f'<div class="vc-progress">{_e(_STAGE_TEXT.get(stage, "Working"))}…</div>'



def card_row_html(cards: list[CardView]) -> str:
    return '<div class="vc-cards">' + "".join(product_card_html(c) for c in sorted(cards, key=lambda c: c.rank)) + "</div>"


_TABLE_COLUMNS = [("Product", "Product"), ("Price", "Price"), ("Rating", "Rating"), ("Material", "Materials"),
                  ("Age", "Age"), ("Source", "Source"), ("Citation", "Citations")]


def comparison_table_html(rows: list[dict]) -> str:
    """The on-screen comparison table from INSTRUCTION.md (Product | Price | Rating | ... | Source | Citation)."""
    head = "".join(f"<th>{name}</th>" for name, _ in _TABLE_COLUMNS)
    body = []
    for row in rows:
        cells = []
        for name, key in _TABLE_COLUMNS:
            value = row.get(key, "")
            if key == "Price":
                cells.append(f'<td><b>{_e(value)}</b><div class="vc-sub">{_e(row.get("Price source", ""))}</div></td>')
            elif key == "Citations":
                cells.append("<td>" + " ".join(f'<span class="vc-cite">{_e(c)}</span>' for c in str(value).split())
                             + "</td>")
            else:
                cells.append(f"<td>{_e(value)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f'<table class="vc-table"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def sources_html(sources: list[dict]) -> str:
    """One line of source pills: private doc ids, and live listings as links."""
    pills = []
    for s in sources:
        if s["kind"] == "web" and s.get("url"):
            pills.append(f'<a class="vc-source" href="{_e(s["url"])}" target="_blank" rel="noopener" '
                         f'title="{_e(s["title"])}">{_e(s.get("domain") or s["cite_id"])} ↗</a>')
        else:
            pills.append(f'<span class="vc-source vc-mono" title="{_e(s["title"])}">{_e(s["cite_id"])}</span>')
    return '<div class="vc-sources"><span class="vc-sources-label">Sources</span>' + "".join(pills) + "</div>"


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
