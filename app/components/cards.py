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


def _link(url: str, text: str, cls: str = "") -> str:
    c = f' class="{cls}"' if cls else ""
    return f'<a{c} href="{_e(url)}" target="_blank" rel="noopener">{text}</a>'


def _title(card: CardView) -> str:
    """The title opens the catalog's product page; without one, the live listing (if any)."""
    url = card.product_url or card.live_url
    return _link(url, _e(card.title)) if url else _e(card.title)


def _live_line(card: CardView) -> str:
    if not card.live_url:
        return ""
    store = _e(card.live_store or "store")
    return f'<div class="vc-live">{_link(card.live_url, f"Live listing · {store} ↗")}</div>'


def product_card_html(card: CardView) -> str:
    """Image, title, price, rating and one meta line, like a shopping card in ChatGPT. Ids and reasons live in the
    answer text and the comparison table, not on the card."""
    title = _title(card)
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
        + _live_line(card)
        + _highlights(card)
        + "</div></div>"
    )


def _highlights(card: CardView) -> str:
    if not card.highlights:
        return ""
    return '<ul class="vc-hl">' + "".join(f"<li>{_e(h)}</li>" for h in card.highlights) + "</ul>"


def single_card_html(card: CardView) -> str:
    """One product as a horizontal card (image left), for answers like "Which one is cheapest?"."""
    title = _title(card)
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
        + _live_line(card)
        + _highlights(card)
        + "</div></div>"
    )


def caveats_html(caveats: list[str]) -> str:
    """The agent's caveats (price conflicts, relaxed preferences, unavailable live data, child-safety notes)."""
    return "".join(f'<div class="vc-caveat"><span>⚠️</span><div>{_e(c)}</div></div>' for c in caveats)


def follow_up_html(text: str) -> str:
    return f'<div class="vc-follow">{_e(text)}</div>'


_STAGE_TEXT = {"asr": "Transcribing", "agent": "Searching and writing the answer", "tts": "Preparing the spoken answer"}


_SPARK = (  # four toy-coloured petals; the row turns and breathes while a turn runs (static with reduced motion)
    '<span class="vc-spark" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18">'
    '<ellipse cx="12" cy="6" rx="3" ry="5" fill="#257de0"/><ellipse cx="18" cy="12" rx="5" ry="3" fill="#f47230"/>'
    '<ellipse cx="12" cy="18" rx="3" ry="5" fill="#00b894"/><ellipse cx="6" cy="12" rx="5" ry="3" fill="#f2a600"/>'
    '</svg></span>')


def progress_html(stage: str) -> str:
    """The line shown while a turn runs, one per pipeline stage (`on_stage`): an animated mark, then the stage."""
    return (f'<div class="vc-progress-row">{_SPARK}'
            f'<span class="vc-progress">{_e(_STAGE_TEXT.get(stage, "Working"))}…</span></div>')



def card_row_html(cards: list[CardView]) -> str:
    return '<div class="vc-cards">' + "".join(product_card_html(c) for c in sorted(cards, key=lambda c: c.rank)) + "</div>"


_TABLE_COLUMNS = [("Product", "Product"), ("Price", "Price"), ("Rating", "Rating"), ("Material", "Materials"),
                  ("Age", "Age"), ("Source", "Source"), ("Citation", "Citations")]


def record_html(rec: dict) -> str:
    """One citation the shopper can open: a private id unfolds into the catalog record the answer used; a W id is
    a link to the live listing."""
    if rec["kind"] == "web":
        if not rec.get("url"):
            return f'<span class="vc-cite">{_e(rec["cite_id"])}</span>'
        return _link(rec["url"], f'{_e(rec["cite_id"])} · {_e(rec.get("domain") or "")} ↗', "vc-cite")
    facts = " · ".join(_e(x) for x in (rec.get("price"), rec.get("rating"), rec.get("age"), rec.get("materials")) if x)
    parts = [f'<div class="vc-rec-title">{_e(rec.get("title") or "")}</div>', f'<div>{facts}</div>']
    if rec.get("features"):
        parts.append(f'<div class="vc-rec-q">{_e(rec["features"])}</div>')
    parts += [f'<div class="vc-rec-q">Review: “{_e(r)}”</div>' for r in rec.get("reviews") or []]
    if rec.get("url"):
        parts.append(f'<div>{_link(rec["url"], "View on Amazon (2020 listing) ↗")}</div>')
    return (f'<details class="vc-rec"><summary class="vc-cite">{_e(rec["cite_id"])}</summary>'
            f'<div class="vc-rec-body"><div class="vc-sub">Catalog record (January 2020 snapshot)</div>{"".join(parts)}</div></details>')


def comparison_table_html(rows: list[dict], records: dict[str, dict] | None = None) -> str:
    """The on-screen comparison table from INSTRUCTION.md (Product | Price | Rating | ... | Source | Citation).
    With `records`, each citation can be opened (see record_html)."""
    records = records or {}
    head = "".join(f"<th>{name}</th>" for name, _ in _TABLE_COLUMNS)
    body = []
    for row in rows:
        cells = []
        for name, key in _TABLE_COLUMNS:
            value = row.get(key, "")
            if key == "Price":
                cells.append(f'<td><b>{_e(value)}</b><div class="vc-sub">{_e(row.get("Price source", ""))}</div></td>')
            elif key == "Citations":
                cells.append("<td>" + " ".join(record_html(records[c]) if c in records else f'<span class="vc-cite">{_e(c)}</span>'
                                               for c in str(value).split()) + "</td>")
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
        elif s.get("kind") == "private" and "price" in s:
            pills.append(record_html(s))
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
