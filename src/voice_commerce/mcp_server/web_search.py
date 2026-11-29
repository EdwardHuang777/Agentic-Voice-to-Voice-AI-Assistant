"""Web-search providers, normalized to WebSearchOutput. Owner: B (EdwardHuang777); internal to the MCP server.

    fetch(inp: WebSearchInput) -> WebSearchOutput        raises ToolFailure on any provider problem

settings.web_search_provider:
  * 'serper': Serper's Google Search API (https://serper.dev). mode='shopping' calls /shopping (Google Shopping
    listings: merchant, USD price, rating; 2 credits per call); mode='web' calls /search (organic results; 1 credit).
    Only the API's own results are used: no page is ever scraped (INSTRUCTION.md: respect API terms).
  * 'mock': offline fixtures from settings.web_mock_fixtures, for development, tests, and E (lucylyx03)'s fault
    injection. Format and fault modes are documented in docs/mcp_server.md § Mock provider.

Normalization (verified against real Serper responses, 2026-11-29; samples in tests/fixtures/serper_responses.json):
  * Shopping listings link to Google Shopping (google.com/search?ibp=oshop&prds=catalogid:<productId>...), and about
    40% come without a `link`; those get the same URL built from `productId`, so no listing is lost. The store is
    returned as `merchant`. Serper returns ~40 listings whatever is asked, so they are re-ranked by how many query
    words their title contains (ties keep Google's order) before the top `max_results` are kept.
  * `price` is USD only: the first plain-$ amount ('AU$', 'C$'... are ignored), and for organic results on a
    non-US country domain (.com.au, .co.uk...) the snippet price is dropped because its currency is unknown.
  * `availability` is inferred from listing text (`parse_availability`); Google Shopping rarely states stock, so it
    is usually null there rather than guessed.
Caching, rate limiting, result filtering and logging happen one level up, in tools.py.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import httpx

from voice_commerce.config import settings
from voice_commerce.mcp_server.errors import ToolFailure
from voice_commerce.mcp_server.policy import host_of
from voice_commerce.schemas import WebResult, WebSearchInput, WebSearchOutput, utcnow

SERPER_BASE = "https://google.serper.dev"
RETRY_BACKOFF_S = 0.5
FAULTS = {"timeout", "provider_error", "rate_limited", "empty"}

# ── parsing helpers ───────────────────────────────────────────────────────────────────────────

# A "$" directly after letters is another dollar (AU$, C$, NZ$, HK$...), never USD.
_MONEY = re.compile(r"(?<![A-Za-z])\$\s?(\d[\d,]*(?:\.\d{1,2})?)|(\d[\d,]*\.\d{2})\s?(?:USD|usd)\b")
_FOREIGN_TLD = re.compile(r"\.(?!us$)[a-z]{2}$")   # a two-letter country TLD other than .us
_WORD = re.compile(r"[a-z0-9]+")
_OUT = re.compile(r"\b(out of stock|sold out|currently unavailable|unavailable|no longer available|backorder(?:ed)?|discontinued)\b", re.IGNORECASE)
_LIMITED = re.compile(r"\b(only \d+ left|limited stock|low stock|few left|almost gone|limited availability)\b", re.IGNORECASE)
_IN = re.compile(r"\b(in stock|in-stock|available now|ready to ship|ships (?:today|tomorrow|in|within)|"
                 r"(?:free )?(?:delivery|shipping)|pick ?up (?:today|available|in store)|get it by|arrives)\b", re.IGNORECASE)


def parse_price(value: Any) -> tuple[float | None, str | None]:
    """'$21.49' | '$1,299.00 now' | '21.49 USD' | '$15.99 - $44.99' (lower end) | 21.49 -> (price, display)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (float(value), f"${value:,.2f}") if value > 0 else (None, None)
    if not isinstance(value, str):
        return None, None
    m = _MONEY.search(value)
    if not m:
        return None, None
    price = float((m.group(1) or m.group(2)).replace(",", ""))
    return (price, f"${price:,.2f}") if price > 0 else (None, None)


def parse_availability(*texts: str | None) -> str | None:
    """Infer availability from listing text. Precedence: out_of_stock > limited > in_stock; None if no signal.
    A listing that offers delivery, shipping or pickup counts as in_stock (it can be bought now)."""
    text = " ".join(t for t in texts if t)
    if not text:
        return None
    if _OUT.search(text):
        return "out_of_stock"
    if _LIMITED.search(text):
        return "limited"
    if _IN.search(text):
        return "in_stock"
    return None


def is_foreign_site(host: str | None) -> bool:
    """True for country-code domains other than .us (bigw.com.au, argos.co.uk, amazon.ca): prices there aren't USD."""
    return bool(host and _FOREIGN_TLD.search(host))


def query_coverage(query: str, title: str) -> float:
    """Share of the query's words (2+ characters) found in the title: 'Crayola Farm Animals Wooden Puzzle' vs
    'Farm Animals Wooden Puzzle' -> 0.8."""
    words = {w for w in _WORD.findall(query.lower()) if len(w) > 1}
    if not words:
        return 0.0
    title_words = set(_WORD.findall(title.lower()))
    return len(words & title_words) / len(words)


def _rating(value: Any) -> float | None:
    try:
        r = float(value)
    except (TypeError, ValueError):
        return None
    return r if 0 < r <= 5 else None


# ── Serper ────────────────────────────────────────────────────────────────────────────────────

def shopping_url(title: str, product_id: str, gl: str) -> str:
    """The Google Shopping URL Serper uses for listings, rebuilt for listings that come without one."""
    return (f"https://www.google.com/search?ibp=oshop&q={quote_plus(title)}&prds=catalogid:{quote_plus(product_id)}"
            f"&gl={quote_plus(gl)}&udm=28")


def _review_note(item: dict) -> str:
    rating, count = _rating(item.get("rating")), item.get("ratingCount")
    if rating is None:
        return ""
    return f"rated {rating:g}/5" + (f" ({count} reviews)" if count not in (None, "") else "")


def _serper_shopping_item(item: dict, gl: str = "us") -> WebResult | None:
    title = item.get("title") or ""
    url = item.get("link") or ""
    if not url and item.get("productId") and title:
        url = shopping_url(title, str(item["productId"]), gl)
    if not url:
        return None
    price, display = parse_price(item.get("price"))
    merchant = (item.get("source") or "").strip() or None
    parts = [merchant or "", display or "", _review_note(item), item.get("delivery") or "", item.get("offers") or ""]
    return WebResult(
        title=title,
        url=url,
        snippet=" · ".join(p for p in parts if p),
        price=price,
        price_display=display,
        availability=parse_availability(item.get("delivery"), item.get("offers"), title),
        rating=_rating(item.get("rating")),
        source_domain=host_of(url) or None,
        merchant=merchant,
    )


def _serper_organic_item(item: dict) -> WebResult | None:
    url = item.get("link") or ""
    if not url:
        return None
    snippet = item.get("snippet") or ""
    host = host_of(url)
    price, display = (None, None) if is_foreign_site(host) else parse_price(item.get("price"))
    if price is None and not is_foreign_site(host):
        price, display = parse_price(snippet)
    return WebResult(
        title=item.get("title") or "",
        url=url,
        snippet=snippet,
        price=price,
        price_display=display,
        availability=parse_availability(snippet),
        rating=_rating(item.get("rating")),
        source_domain=host or None,
    )


def normalize_serper(payload: dict, mode: str, max_results: int, query: str = "") -> list[WebResult]:
    items = [i for i in (payload.get("shopping" if mode == "shopping" else "organic") or []) if isinstance(i, dict)]
    if mode == "shopping":
        gl = (payload.get("searchParameters") or {}).get("gl") or settings.web_country
        out = [r for r in (_serper_shopping_item(i, gl) for i in items) if r is not None]
        if query:   # stable sort: equal coverage keeps Google's order
            out.sort(key=lambda r: -query_coverage(query, r.title))
    else:
        out = [r for r in (_serper_organic_item(i) for i in items) if r is not None]
    return out[:max_results]


def _serper_error(resp: httpx.Response) -> ToolFailure:
    code = resp.status_code
    if code in (401, 403):
        return ToolFailure("provider_error", "Serper rejected the API key (check SERPER_API_KEY)")
    if code == 429:
        retry = resp.headers.get("retry-after")
        try:
            retry_s = float(retry) if retry else 30.0
        except ValueError:
            retry_s = 30.0
        return ToolFailure("rate_limited", "Serper quota or rate limit reached", retry_after_s=retry_s)
    if code == 400:
        return ToolFailure("invalid_arguments", f"Serper rejected the request: {resp.text[:200]}")
    return ToolFailure("provider_error", f"Serper returned HTTP {code}")


def fetch_serper(inp: WebSearchInput, client: httpx.Client | None = None) -> WebSearchOutput:
    if not settings.serper_api_key:
        raise ToolFailure("provider_error", "web search is not configured: SERPER_API_KEY is not set")
    endpoint = "/shopping" if inp.mode == "shopping" else "/search"
    body = {"q": inp.query, "gl": settings.web_country, "hl": "en"}
    headers = {"X-API-KEY": settings.serper_api_key, "Content-Type": "application/json"}
    own_client = client is None
    client = client or httpx.Client(base_url=SERPER_BASE, timeout=settings.web_timeout_s)
    started = time.perf_counter()
    try:
        for attempt in range(2):
            try:
                resp = client.post(endpoint, json=body, headers=headers)
            except httpx.TimeoutException:
                if attempt == 0:
                    continue
                raise ToolFailure("timeout", f"Serper did not answer within {settings.web_timeout_s:g} s") from None
            except httpx.HTTPError as e:
                raise ToolFailure("provider_error", f"could not reach Serper: {type(e).__name__}") from None
            if resp.status_code >= 500 and attempt == 0:
                time.sleep(RETRY_BACKOFF_S)
                continue
            if resp.status_code != 200:
                raise _serper_error(resp)
            try:
                payload = resp.json()
            except ValueError:
                raise ToolFailure("provider_error", "Serper returned a non-JSON response") from None
            return WebSearchOutput(
                query=inp.query,
                results=normalize_serper(payload, inp.mode, inp.max_results, inp.query),
                provider="serper",
                fetched_at=utcnow(),
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        raise ToolFailure("provider_error", "Serper failed after one retry")
    finally:
        if own_client:
            client.close()


# ── mock ──────────────────────────────────────────────────────────────────────────────────────

_MOCK_LOCK = threading.Lock()
_MOCK_CACHE: dict[Path, tuple[float, dict]] = {}


def _load_fixtures(path: Path) -> dict:
    """Re-read the fixture file whenever it changes, so E can edit cases without restarting the server."""
    mtime = path.stat().st_mtime
    with _MOCK_LOCK:
        hit = _MOCK_CACHE.get(path)
        if hit and hit[0] == mtime:
            return hit[1]
        data = json.loads(path.read_text(encoding="utf-8"))
        _MOCK_CACHE[path] = (mtime, data)
        return data


def fetch_mock(inp: WebSearchInput) -> WebSearchOutput:
    path = Path(settings.web_mock_fixtures)
    try:
        data = _load_fixtures(path)
    except (OSError, ValueError) as e:
        raise ToolFailure("provider_error", f"mock fixtures unreadable ({path.name}): {e}") from None
    q = inp.query.lower()
    case = next((c for c in data.get("cases", []) if all(w.lower() in q for w in c.get("match", []))), None)
    started = time.perf_counter()
    if case and case.get("delay_s"):
        time.sleep(float(case["delay_s"]))
    fault = (case or {}).get("fault")
    if fault == "timeout":
        raise ToolFailure("timeout", "mock fault: the search provider timed out")
    if fault == "provider_error":
        raise ToolFailure("provider_error", "mock fault: the search provider returned an error")
    if fault == "rate_limited":
        raise ToolFailure("rate_limited", "mock fault: the search provider rate-limited us", retry_after_s=30.0)
    response = {} if fault == "empty" else ((case or {}).get("response") or data.get("default") or {})
    results = [WebResult.model_validate(r) for r in response.get("results", [])][: inp.max_results]
    return WebSearchOutput(query=inp.query, results=results, provider="mock", fetched_at=utcnow(),
                           latency_ms=(time.perf_counter() - started) * 1000)


def fetch(inp: WebSearchInput) -> WebSearchOutput:
    provider = settings.web_search_provider
    if provider == "serper":
        return fetch_serper(inp)
    if provider == "mock":
        return fetch_mock(inp)
    raise ToolFailure("provider_error", f"unknown WEB_SEARCH_PROVIDER {provider!r} (use 'serper' or 'mock')")
