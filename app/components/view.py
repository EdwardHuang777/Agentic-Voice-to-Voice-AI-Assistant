"""AgentResult -> what the UI shows (cards, table, sources). Owner: D (T0MYYY). No Streamlit import.

Grounding: every value comes from the result or from `ProductHit`s retrieved earlier in the same session (matched
by doc_id). Missing data is shown as missing ("Price unavailable", "No rating"), never filled in.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlparse

from voice_commerce.schemas import AgentResult, Citation, ProductHit, Recommendation, SafetyDecision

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
    highlights: list[str] = field(default_factory=list)
    product_url: str | None = None    # the catalog's Amazon page (2020 snapshot)
    live_store: str | None = None     # the store of the matched live listing, when there is one


def evidence_index(results: list[AgentResult]) -> dict[str, ProductHit]:
    """Every ProductHit from rag.search results and evidence packages across the session; later turns overwrite
    earlier ones (a price-check turn has no rag.search, but its evidence holds the products it asked about)."""
    index: dict[str, ProductHit] = {}
    for result in results:
        if getattr(result, "evidence", None):   # the evidence package (newer agents); rag.search results otherwise
            for p in result.evidence.products:
                index[p.doc_id] = p.hit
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


Display = Literal["products", "single_product", "comparison", "text", "safety"]


def display_of(result: AgentResult) -> Display:
    """The layout the agent chose (`display`), or one derived like before when it didn't set one."""
    if blocking_decision(result) or result.display == "safety":
        return "safety"
    if not result.recommendations:
        return "text"
    return result.display or "products"


def lead_markdown(result: AgentResult) -> str:
    """`answer_lead` when the agent wrote one (the cards carry the details), else the full `answer_text`.
    The agent's lead has no ids in it: the source pills come from the structured `citations` (one "Catalog" pill for
    the private documents, one pill per live store). A lead with inline tokens (older agent results, the mock
    fixture) still has its tokens turned into pills."""
    lead = result.answer_lead
    if not lead or _CITATION.search(lead):
        return answer_markdown(lead or result.answer_text, result.citations)
    pills = [":gray-badge[Catalog]"] if any(c.kind == "private" for c in result.citations) else []
    pills += [f":blue-badge[{store}]" for store in dict.fromkeys(store_name(c) for c in result.citations if c.kind == "web")]
    return " ".join([md_text(lead), *pills])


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
    """Ratings come from Amazon Reviews 2023 (prices are 2020), so they are labelled as Amazon ratings."""
    rating = rec.rating if rec.rating is not None else (hit.rating if hit else None)
    if rating is None:
        return "No rating"
    if rec.rating is not None and rec.rating_count:
        count = rec.rating_count
    else:   # never pair a count with another score
        count = hit.rating_count if hit and hit.rating == rating else None
    return f"★ {rating:.1f} · {count:,} Amazon ratings" if count else f"★ {rating:.1f} Amazon rating"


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
    """Shopping listings rarely state stock, so unknown stock shows nothing."""
    return _AVAILABILITY.get(rec.availability or "", "")


def _product_url(doc_id: str, result: AgentResult, hit: ProductHit | None) -> str | None:
    url = next((c.url for c in result.citations if c.kind == "private" and (c.doc_id or c.cite_id) == doc_id and c.url), None)
    url = url or (hit.product_url if hit else None)
    return url if url and url.startswith("http") else None


def _live_store(rec: Recommendation, result: AgentResult) -> str | None:
    if not rec.live_url:
        return None
    web = next((c for c in result.citations if c.kind == "web" and c.cite_id in rec.citations), None)
    return store_name(web) if web else urlparse(rec.live_url).netloc or None


def card_views(result: AgentResult, index: dict[str, ProductHit]) -> list[CardView]:
    cards = []
    for rec in sorted(result.recommendations, key=lambda r: r.rank):
        hit = index.get(rec.doc_id)
        materials = [] if rec.highlights else rec.materials[:2]   # the highlights already say what it is made of
        chips = [*materials, *([rec.age_range] if rec.age_range else []), *([_availability(rec)] if _availability(rec) else [])]
        cards.append(CardView(
            rank=rec.rank, doc_id=rec.doc_id, title=rec.title, brand=rec.brand, image_url=_image_url(hit),
            price_text=_money(rec.price) if rec.price is not None else "Price unavailable",
            price_label=_price_label(rec), conflict_note=rec.conflict_note, rating_text=_rating_text(rec, hit),
            chips=chips, unit_price_text=_unit_price(rec), why=rec.why, citations=list(rec.citations),
            live_url=rec.live_url, highlights=list(rec.highlights[:2]),
            product_url=_product_url(rec.doc_id, result, hit), live_store=_live_store(rec, result)))
    return cards


def md_text(text: str) -> str:
    """Escape `$` so Streamlit markdown shows prices instead of rendering `$12 ... $25` as math."""
    return text.replace("$", "\\$")


def store_name(c: Citation) -> str:
    """The store behind a live source. Shopping URLs are all google.com, so the agent puts the store at the end of
    the title ("… · eBay - courage1037"); fall back to the URL's domain, then the cite id."""
    if " · " in c.title:
        return c.title.rsplit(" · ", 1)[1].strip()
    return urlparse(c.url).netloc if c.url else c.cite_id


def answer_markdown(answer_text: str, citations: list[Citation]) -> str:
    """Citation tokens become small source pills, like ChatGPT/Claude: "Catalog" for a private doc id, the site's
    domain for a live web source (the ids themselves are listed in the comparison table and the sources line)."""
    by_id = {c.cite_id: c for c in citations}

    def pill(m: re.Match) -> str:
        token = m.group(1)
        if token.startswith("amz-"):
            return ":gray-badge[Catalog]"
        c = by_id.get(token)
        return f":blue-badge[{store_name(c) if c else token}]"
    return _CITATION.sub(pill, md_text(answer_text))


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
            "domain": store_name(c) if c.kind == "web" else "",
            "snippet": (hit.features_snippet if hit else "") if c.kind == "private" else _web_snippet(result, c.url),
        })
    return rows


def _clip(text: str, n: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def citation_records(result: AgentResult, index: dict[str, ProductHit]) -> dict[str, dict]:
    """cite_id -> what opening that citation shows: the catalog record a private id stands for (the evidence the
    answer used), or the live listing a W id links to. Values are plain text; the HTML layer escapes them."""
    records: dict[str, dict] = {}
    for c in result.citations:
        if c.kind == "web":
            records[c.cite_id] = {"cite_id": c.cite_id, "kind": "web", "title": c.title, "url": c.url,
                                  "domain": store_name(c)}
            continue
        hit = index.get(c.doc_id or c.cite_id)
        rec = next((r for r in result.recommendations if r.doc_id == (c.doc_id or c.cite_id)), None)
        price = hit.price if hit else (rec.catalog_price if rec else None)
        records[c.cite_id] = {
            "cite_id": c.cite_id, "kind": "private", "title": hit.title if hit else c.title,
            "url": _product_url(c.doc_id or c.cite_id, result, hit),
            "price": f"{_money(price)} (Jan 2020 catalog)" if price is not None else "No catalog price",
            "rating": (f"★ {hit.rating:.1f}" + (f" · {hit.rating_count:,} ratings" if hit.rating_count else "")) if hit and hit.rating is not None else "No rating",
            "age": (hit.age_range if hit else None) or "",
            "materials": ", ".join(hit.materials) if hit else "",
            "features": _clip(hit.features_snippet) if hit and hit.features_snippet else "",
            "reviews": [_clip(x, 160) for x in (hit.review_snippets[:2] if hit else [])],
        }
    return records
