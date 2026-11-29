"""B (EdwardHuang777): unit tests for the MCP server's building blocks (no MCP session, no network)."""
import dataclasses
import json
from pathlib import Path

import httpx
import pytest

from voice_commerce import config
from voice_commerce.mcp_server import policy, web_search
from voice_commerce.mcp_server.cache import TTLCache, normalize_query
from voice_commerce.mcp_server.errors import ToolFailure
from voice_commerce.mcp_server.rate_limit import TokenBucket
from voice_commerce.schemas import WebResult, WebSearchInput

FIXTURES = Path(__file__).parent / "fixtures"
SERPER = json.loads((FIXTURES / "serper_responses.json").read_text())   # real responses, see _comment
QUERY = "Crayola Farm Animals Wooden Puzzle"


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def use_settings(monkeypatch, **overrides):
    s = dataclasses.replace(config.settings, **overrides)
    for mod in (policy, web_search):
        monkeypatch.setattr(mod, "settings", s)
    return s


# ── price / availability ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("$21.49", 21.49), ("$1,299.00 now", 1299.0), ("21.49 USD", 21.49), ("$15.99 - $44.99", 15.99),
    (19.97, 19.97), ("Out of stock", None), ("Free", None), (None, None), ("$0.00", None), (True, None),
    ("AU$24.00", None), ("C$ 15.99", None), ("NZ$9.99 or $7.50", 7.5),
])
def test_parse_price(raw, expected):
    assert web_search.parse_price(raw)[0] == expected


@pytest.mark.parametrize("texts, expected", [
    (("Free delivery by Thu",), "in_stock"), (("In stock",), "in_stock"), (("Only 2 left",), "limited"),
    (("Currently unavailable",), "out_of_stock"), (("Sold out", "Free delivery"), "out_of_stock"),
    (("Pickup today",), "in_stock"), (("Great reviews",), None), ((None, ""), None),
])
def test_parse_availability(texts, expected):
    assert web_search.parse_availability(*texts) == expected


# ── Serper normalization ──────────────────────────────────────────────────────────────────────

def test_normalize_serper_shopping_real_response():
    items = SERPER["shopping"]["shopping"]
    out = web_search.normalize_serper(SERPER["shopping"], "shopping", 10, QUERY)
    assert len(out) == len(items) == 10                    # listings without a `link` are kept (URL rebuilt)
    by_id = {i["productId"]: i for i in items}
    for r in out:
        assert r.url.startswith("https://www.google.com/search?ibp=oshop") and r.source_domain == "google.com"
        assert r.merchant and r.price is not None and r.merchant in r.snippet
    no_link = next(i for i in items if not i.get("link"))
    rebuilt = next(r for r in out if f"catalogid:{no_link['productId']}" in r.url)
    assert rebuilt.title == no_link["title"] and rebuilt.merchant == no_link["source"]
    rated = next(r for r in out if by_id[r.url.split("catalogid:")[1].split("&")[0].split(",")[0]].get("rating"))
    assert isinstance(rated.rating, float) and "rated" in rated.snippet
    assert all(r.availability is None for r in out)        # Google Shopping states no stock: null, never guessed


def test_shopping_results_reranked_by_query_coverage():
    top4 = web_search.normalize_serper(SERPER["shopping"], "shopping", 4, QUERY)
    assert [r.title[:40] for r in top4] == [               # 4/5 query words each; ties keep Google's order (1, 2, 3, 6)
        "Tabitha Paige Farm Animals Wooden Puzzle",
        "Paint Your Own Wooden Farm Animal Puzzle",          # its full title ends with "...Crayola Paints"
        "Farm Animals Chunky Wooden Puzzle Set",
        "Lucas & Friends Jumbo Wooden Farm Animal",
    ]
    assert web_search.query_coverage(QUERY, "Mushie Wooden Dino Puzzle") == 0.4   # Google's #4, demoted
    google_order = web_search.normalize_serper(SERPER["shopping"], "shopping", 4)  # no query: Google's order
    assert google_order[3].title == "Mushie Wooden Dino Puzzle"


def test_normalize_serper_organic_real_response():
    out = web_search.normalize_serper(SERPER["search"], "web", 10, QUERY)
    by_host = {r.source_domain: r for r in out}
    assert by_host["etsy.com"].price == 11.04             # "($11.04 - $13.80)" on a US site: lower end, USD
    assert by_host["etsy.com"].rating == 4.9
    assert all(by_host[h].price is None for h in by_host if h.endswith(".au"))   # Australian sites: currency unknown
    assert web_search.is_foreign_site("bigw.com.au") and web_search.is_foreign_site("amazon.ca")
    assert not web_search.is_foreign_site("etsy.com") and not web_search.is_foreign_site("shop.example.us")


def _serper_client(handler) -> httpx.Client:
    return httpx.Client(base_url=web_search.SERPER_BASE, transport=httpx.MockTransport(handler))


def test_fetch_serper_success_sends_key_and_query(monkeypatch):
    use_settings(monkeypatch, serper_api_key="test-key", web_country="us")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"], seen["key"], seen["body"] = request.url.path, request.headers["X-API-KEY"], json.loads(request.content)
        return httpx.Response(200, json=SERPER["shopping"])

    out = web_search.fetch_serper(WebSearchInput(query="crayola puzzle", max_results=2), client=_serper_client(handler))
    assert seen == {"path": "/shopping", "key": "test-key", "body": {"q": "crayola puzzle", "gl": "us", "hl": "en"}}
    assert out.provider == "serper" and len(out.results) == 2


@pytest.mark.parametrize("status, headers, error", [
    (401, {}, "provider_error"), (403, {}, "provider_error"), (400, {}, "invalid_arguments"),
    (429, {"retry-after": "12"}, "rate_limited"),
])
def test_fetch_serper_http_errors(monkeypatch, status, headers, error):
    use_settings(monkeypatch, serper_api_key="k")
    client = _serper_client(lambda r: httpx.Response(status, headers=headers, text="nope"))
    with pytest.raises(ToolFailure) as e:
        web_search.fetch_serper(WebSearchInput(query="x"), client=client)
    assert e.value.tool_error.error == error
    if status == 429:
        assert e.value.tool_error.retry_after_s == 12.0


def test_fetch_serper_retries_5xx_once(monkeypatch):
    use_settings(monkeypatch, serper_api_key="k")
    monkeypatch.setattr(web_search, "RETRY_BACKOFF_S", 0)
    calls = []

    def flaky(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, json=SERPER["shopping"])

    assert web_search.fetch_serper(WebSearchInput(query="x"), client=_serper_client(flaky)).results
    calls.clear()
    with pytest.raises(ToolFailure) as e:
        web_search.fetch_serper(WebSearchInput(query="x"), client=_serper_client(lambda r: (calls.append(1), httpx.Response(500))[1]))
    assert e.value.tool_error.error == "provider_error" and len(calls) == 2


def test_fetch_serper_timeout_and_missing_key(monkeypatch):
    use_settings(monkeypatch, serper_api_key="k")

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ToolFailure) as e:
        web_search.fetch_serper(WebSearchInput(query="x"), client=_serper_client(slow))
    assert e.value.tool_error.error == "timeout"
    use_settings(monkeypatch, serper_api_key="")
    with pytest.raises(ToolFailure) as e:
        web_search.fetch_serper(WebSearchInput(query="x"))
    assert e.value.tool_error.error == "provider_error" and "SERPER_API_KEY" in e.value.tool_error.message


# ── cache / rate limit ────────────────────────────────────────────────────────────────────────

def test_ttl_cache_expiry_and_lru():
    clock = Clock()
    c = TTLCache(ttl_s=60, max_entries=2, clock=clock)
    c.put(("a",), 1)
    clock.t += 59
    assert c.get(("a",)) == 1
    clock.t += 1
    assert c.get(("a",)) is None                       # expired at exactly the TTL
    c.put(("x",), 1), c.put(("y",), 2), c.get(("x",)), c.put(("z",), 3)
    assert c.get(("y",)) is None and c.get(("x",)) == 1 and c.get(("z",)) == 3   # y was least recently used
    assert normalize_query("  Crayola   PUZZLE ") == "crayola puzzle"


def test_token_bucket_burst_refill_retry_after():
    clock = Clock()
    b = TokenBucket(per_minute=2, clock=clock)
    assert b.try_acquire()[0] and b.try_acquire()[0]
    ok, retry = b.try_acquire()
    assert not ok and retry == 30.0                    # 2/min -> one token every 30 s
    clock.t += 30
    assert b.try_acquire()[0]


# ── policy ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("query, blocked", [
    ("my email is jane.doe@example.com", True), ("call me at (312) 555-0199", True),
    ("card 4111 1111 1111 1111 puzzle", True), ("ssn 123-45-6789", True), ("key sk-abcdefghijklmnop1234", True),
    ("LEGO Star Wars 75192 Millennium Falcon", False), ("3-pack of 12 oz play-doh", False),
    ("toys for 3-5 year olds under $25", False), ("1000 piece puzzle", False), ("UPC 071444764117", False),
])
def test_check_query(query, blocked):
    if blocked:
        with pytest.raises(ToolFailure) as e:
            policy.check_query(query)
        assert e.value.tool_error.error == "blocked_by_policy"
    else:
        assert policy.check_query(query) == query


def test_check_query_length_and_whitespace():
    assert policy.check_query("  wooden   toy ") == "wooden toy"
    for bad in ("   ", "x" * 301):
        with pytest.raises(ToolFailure) as e:
            policy.check_query(bad)
        assert e.value.tool_error.error == "invalid_arguments"


def test_filter_results_scheme_dedupe_allowlist(monkeypatch):
    rs = [WebResult(title="a", url="https://www.walmart.com/ip/1"), WebResult(title="dup", url="https://www.walmart.com/ip/1"),
          WebResult(title="js", url="javascript:alert(1)"), WebResult(title="t", url="https://shop.target.com/p/2"),
          WebResult(title="other", url="https://evil.example.com/x")]
    use_settings(monkeypatch, web_allowed_domains="")
    kept, dropped = policy.filter_results(rs)
    assert [r.title for r in kept] == ["a", "t", "other"] and dropped == 2
    use_settings(monkeypatch, web_allowed_domains="walmart.com, target.com")
    kept, _ = policy.filter_results(rs)
    assert [r.title for r in kept] == ["a", "t"]


def test_allowlist_matches_merchant_for_google_shopping_links(monkeypatch):
    g = "https://www.google.com/search?ibp=oshop&q=x&prds=catalogid:{}"
    rs = [WebResult(title="a", url=g.format(1), merchant="Target"), WebResult(title="b", url=g.format(2), merchant="eBay - juan214"),
          WebResult(title="c", url=g.format(3), merchant="Etsy"), WebResult(title="d", url=g.format(4), merchant=None)]
    use_settings(monkeypatch, web_allowed_domains="target.com,ebay.com")
    kept, dropped = policy.filter_results(rs)
    assert [r.title for r in kept] == ["a", "b"] and dropped == 2
