# MCP server: tools, schemas, operations

> Owner: **B** (EdwardHuang777). Code: `src/voice_commerce/mcp_server/`. Tests: `tests/test_mcp_server.py`,
> `tests/test_mcp_units.py`.

One MCP server, `voice-commerce-tools`, exposes exactly two tools: **`rag.search`** over the private product
catalog and **`web.search`** for live prices and availability. It is the only way the agent reaches data. C's agent
talks to it over the MCP protocol alone (`initialize`, `tools/list`, `tools/call`) and imports none of its code.

```
 agent (C) ── MCP client ──streamable HTTP──▶  voice-commerce-tools
                                               ├─ rag.search ─▶ policy ─▶ rate limit ─▶ search_products (A) ─▶ audit log
                                               └─ web.search ─▶ policy ─▶ TTL cache ─▶ rate limit ─▶ Serper API ─▶ result filter ─▶ audit log
```

## 1. Running it

```bash
make mcp                        # streamable HTTP on http://127.0.0.1:8765/mcp (MCP_HOST / MCP_PORT)
MCP_TRANSPORT=stdio make mcp    # stdio transport (MCP Inspector, Claude Desktop, tests)
make mcp-schemas                # re-export discovery into docs/schemas/ (after changing a description or schema)
```

Startup loads A's catalog index once (`warm_up`, one embedding call) and logs the URL, the tool list and the web
provider. On fixtures this takes under a second; with the real index it depends on the index size. Keep the server running
while the agent, the UI (`make app`) or ProofAgent work; they all connect to the same process. Logs go to stderr,
so the stdio transport is never corrupted.

| Setting | Default | Meaning |
|---|---|---|
| `MCP_TRANSPORT` | `streamable-http` | `streamable-http` or `stdio` |
| `MCP_HOST`, `MCP_PORT` | `127.0.0.1`, `8765` | Where the HTTP transport listens (the agent uses the same values) |
| `WEB_SEARCH_PROVIDER` | `mock` | `serper` (live) or `mock` (fixtures, no key) |
| `SERPER_API_KEY` | empty | Needed for `serper` |
| `WEB_CACHE_TTL_S` | `180` | Seconds a `web.search` result is cached (spec: 60–300) |
| `WEB_RATE_LIMIT_PER_MIN` | `30` | Upstream Serper calls per minute (cache hits are free) |
| `RAG_RATE_LIMIT_PER_MIN` | `300` | `rag.search` calls per minute |
| `WEB_TIMEOUT_S` | `6` | Per-attempt Serper timeout (one retry on 5xx or timeout) |
| `WEB_COUNTRY` | `us` | Search market (Serper `gl`) |
| `WEB_ALLOWED_DOMAINS` | empty | Optional allowlist of result domains, e.g. `walmart.com,target.com` |
| `WEB_MOCK_FIXTURES` | `tests/fixtures/web_mock.json` | Fixture file for the mock provider (§9) |

**Inspecting it by hand:** `npx @modelcontextprotocol/inspector` and connect to `http://127.0.0.1:8765/mcp`
(transport "Streamable HTTP"), or run the server under it with
`npx @modelcontextprotocol/inspector env MCP_TRANSPORT=stdio python -m voice_commerce.mcp_server.server`.

## 2. Tool discovery

`tools/list` returns, for each tool, the LLM-facing description, a JSON input schema with a description and
bounds for every parameter, a JSON output schema, and MCP annotations. `initialize` also returns server
instructions telling the agent which tool to use when.

| Tool | Title | Parameters | Output | Annotations |
|---|---|---|---|---|
| `rag.search` | Private catalog search | `query` (1–300 chars), `filters: ProductFilters`, `k` (1–20, default 5) | `RagSearchOutput` | read-only, idempotent, closed-world |
| `web.search` | Live web and shopping search | `query` (1–300 chars), `max_results` (1–10, default 5), `mode` (`shopping` \| `web`) | `WebSearchOutput` | read-only, **open-world** |

**Disclosure.** The descriptions are prompt text (the planner reads them to choose tools), so they are published
verbatim in [`docs/schemas/tool_descriptions.md`](schemas/tool_descriptions.md). Their source is
`src/voice_commerce/mcp_server/descriptions.py`. The full discovery payload is in
[`docs/schemas/tools_list.json`](schemas/tools_list.json), with one JSON Schema file per tool and direction in
`docs/schemas/`. A test fails if these exports differ from what the live server serves.

The agent aliases the dotted names to `rag_search` / `web_search` for LLM function calling, because OpenAI and
Anthropic reject `.` in function names. MCP itself allows them.

## 3. `rag.search`: private catalog

Wraps A's `search_products()` (hybrid BM25 + embedding search over the kids' toys & baby catalog, with exact
metadata filters). The filter and score semantics are A's, documented in `docs/data_and_indexing.md`. In short:
price bounds are inclusive and exclude unpriced items, `child_age_years` keeps unknown ages but marks them,
category/brand are substring matches, and `total_candidates = 0` means nothing satisfies the filters.

Example call (`tools/call` arguments):

```json
{"query": "eco-friendly wooden toy", "filters": {"max_price": 25, "child_age_years": 3}, "k": 1}
```

Result (`structuredContent`, abridged):

```json
{
  "query": "eco-friendly wooden toy",
  "filters_applied": {"max_price": 25.0, "child_age_years": 3.0},
  "results": [{
    "doc_id": "amz-e757234fce03", "sku": "B07PL1C15D",
    "title": "Crayola Farm Animals Wooden Puzzle & Stamps, Educational Toy, Gift for Toddlers, 10Piece",
    "brand": "Crayola", "price": 19.99, "price_per_piece": 2.0, "rating": null,
    "materials": ["wood", "sustainable wood", "non-toxic"], "age_range": "3 years and up",
    "features_snippet": "Handcrafted & SUSTAINABLE: each wooden stamp cutout is handcrafted with durable and sustainable wood. | ...",
    "score": 0.91, "match_reasons": ["vector", "bm25", "filter:max_price", "filter:child_age_years"]
  }],
  "total_candidates": 37,
  "latency_ms": 0.3
}
```

Every result carries `doc_id`, the private citation id the answer cites (`[amz-e757234fce03]`).

## 4. `web.search`: live web and shopping

**Provider: [Serper](https://serper.dev)** (Google Search API). Behaviour below was verified against real responses
on 2026-11-29; two of them are saved, unedited apart from trimming, in `tests/fixtures/serper_responses.json`.

| `mode` | Endpoint | Returns | Serper credits |
|---|---|---|---|
| `shopping` (default) | `POST https://google.serper.dev/shopping` | ~40 Google Shopping listings: title, merchant, USD price, rating | 2 per call |
| `web` | `POST https://google.serper.dev/search` | ~7–10 organic web pages | 1 per call |

Request body: `{"q": <query>, "gl": WEB_COUNTRY, "hl": "en"}` with header `X-API-KEY`. Only the API's own
results are used, and no result page is ever fetched or scraped. Cache hits cost no credits.

**Normalization** to `WebResult` (spec: `{title, url, snippet, price?, availability?}`):

| Field | Shopping listing | Organic result |
|---|---|---|
| `url` | Serper's Google Shopping link (`google.com/search?ibp=oshop&...&prds=catalogid:<productId>`). About 40% of listings come without a link; for those the same URL is built from `productId`, so no listing is lost | `link` |
| `title` | `title` | `title` |
| `merchant` | the store (`source`): "Target", "Etsy", "eBay - seller", ... | null |
| `snippet` | `merchant · price · rated R/5 (N reviews)` | `snippet` |
| `price` / `price_display` | first plain-`$` amount in `price` (prices are USD for `gl=us`) | `price` field, else the first plain-`$` amount in the snippet, **except on non-US country domains** (`.com.au`, `.co.uk`, `.ca`, ...), where the currency is unknown and the price is left null |
| `availability` | from listing text when it says so; Google Shopping almost never does, so usually **null** | from the snippet ("in stock", "sold out", ...) |
| `rating` | `rating` (string or number) if in (0, 5] | `rating` if present |
| `source_domain` | host of `url` (`google.com`) | host of `url`, without `www.` |

Amounts written as `AU$`, `C$`, `NZ$`, ... are never read as US dollars.

**Ranking.** Serper returns ~40 shopping listings whatever `max_results` is, in Google's order, which mixes in
other brands. Before keeping the top `max_results`, listings are re-ranked by **query coverage**: the share of
the query's words found in the title. Ties keep Google's order. For "Melissa & Doug Safari Wooden Chunky Puzzle" this
lifts the exact product above Google's other picks. Organic results keep Google's order.

`availability` is a text heuristic: `out_of_stock` (out of stock, sold out, unavailable, backordered,
discontinued) beats `limited` (only N left, low/limited stock) beats `in_stock` (in stock, ready to ship, or a
delivery / shipping / pickup offer). With no signal it is `null`, never a guess, and the tool description tells the
agent to say "listed for sale at <merchant>" instead of "in stock".

Real example: `web.search {"query": "Melissa & Doug Farm Animals Jumbo Knob Puzzle", "max_results": 3}` →

```json
{
  "query": "Melissa & Doug Farm Animals Jumbo Knob Puzzle",
  "results": [
    {"title": "Melissa & Doug Farm Animals Jumbo Knob Wooden Peg Puzzle 8 Piece", "merchant": "eBay - harbor",
     "url": "https://www.google.com/search?ibp=oshop&q=Melissa+%26+Doug+Farm+Animals+Jumbo+Knob+Wooden+Peg+Puzzle+8+Piece&prds=catalogid:...",
     "snippet": "eBay - harbor · $36.99", "price": 36.99, "price_display": "$36.99", "availability": null,
     "rating": null, "source_domain": "google.com"},
    {"title": "Wholesale Melissa & Doug Farm Animals Jumbo Knob Wooden Peg Puzzle", "merchant": "McGrocer",
     "snippet": "McGrocer · $40.84 · rated 4.9/5 (...)", "price": 40.84, "rating": 4.9, "...": "..."},
    {"title": "Melissa & Doug Wood Farm Animals Jumbo Knob Puzzle Chunky Pieces", "merchant": "eBay - pamperedgirl1",
     "price": 13.99, "...": "..."}
  ],
  "provider": "serper", "cached": false, "fetched_at": "2026-11-29T...", "latency_ms": 1745.5
}
```

Live latency is about 1–2 s per call; a cache hit takes milliseconds. `fetched_at` is when the provider was called,
and it is kept on cache hits, so the agent can say how fresh a price is.

**What live results mean for the agent.** Matching listings to catalog products (SKU / brand / title similarity) and
handling price conflicts is the agent's job (`agent/reconcile.py`, C). The server reports what the web says. In the
live check, C's `reconcile()` matched catalog item `amz-7bf4d392c47b` (Melissa & Doug Safari Wooden Chunky Puzzle,
$9.99 in 2020) to a live listing with score 1.0 and flagged the price conflict. Many 2020 catalog items are no longer
sold in the US: for "Crayola Farm Animals Wooden Puzzle & Stamps" Google Shopping returns only similar products from
other brands, and the organic results find the Crayola item only at Australian retailers (no USD price). The
agent must then say no live US listing was found rather than quote a similar product's price.

## 5. Errors

Failures never crash the session. Each comes back as an MCP tool result with **`isError: true`**, carrying a
`ToolError` both as `structuredContent` and as JSON text (schema: [`docs/schemas/tool_error.json`](schemas/tool_error.json)):

```json
{"error": "rate_limited", "message": "web.search rate limit reached; retry in 2 s", "retry_after_s": 2.0}
```

| `error` | When |
|---|---|
| `invalid_arguments` | An argument breaks the input schema (`k=99`, `mode="images"`, negative price); a query that is blank or over 300 characters; Serper rejects the request (HTTP 400) |
| `blocked_by_policy` | The query contains personal data or a secret (§8) |
| `rate_limited` | Our limiter is empty, or Serper returns HTTP 429 / out of quota; `retry_after_s` says when to retry |
| `timeout` | Serper did not answer within `WEB_TIMEOUT_S`, twice |
| `provider_error` | Serper unreachable, rejected key (401/403), 5xx after a retry, or a non-JSON reply; the catalog search failed; `SERPER_API_KEY` missing |

Worst-case `web.search` latency is about 2 × `WEB_TIMEOUT_S` + 0.5 s ≈ 12.5 s, inside the agent's 20 s
per-call budget, so the agent always gets a typed error instead of its own timeout. Errors are never cached.
Implementation: tools raise `ToolFailure`; `VoiceCommerceMCP.call_tool` converts it (and argument-validation
errors) into the error result.

## 6. Rate limiting

Token bucket per tool (`rate_limit.py`): capacity = the per-minute limit, refilled continuously, so bursts are
allowed and the long-run rate is capped. An empty bucket returns `rate_limited` with the seconds until the next
token.

- `web.search`: `WEB_RATE_LIMIT_PER_MIN` (30), charged **only for upstream Serper calls**. Its job is protecting
  the search quota, so cache hits are free.
- `rag.search`: `RAG_RATE_LIMIT_PER_MIN` (300), charged per call (a call can send one embedding request).

## 7. Caching

`web.search` results are cached in memory for `WEB_CACHE_TTL_S` seconds (180; spec 60–300) by `cache.py`:

- Key: `(provider, mode, normalized query, max_results, allowlist)`, where the query is lowercased and
  whitespace-collapsed, so "Crayola  PUZZLE" and "crayola puzzle" share one entry.
- Only successes are stored. The cache holds at most 512 entries, least recently used evicted first. It is thread-safe.
- A hit returns `cached: true` and the original `fetched_at`, and the audit log records it.

`rag.search` is not cached here. A already caches query embeddings, and the search itself takes milliseconds.

## 8. Tool-level safety

These restrictions hold for every client, whatever the agent's own guardrails do (INSTRUCTION.md "Safety": tool
and domain restrictions, protection of secrets):

- **No personal data or secrets leave the server.** Both tools send the query to a hosted API (embeddings or
  search), so a query containing an email address, phone number, SSN, payment card number (Luhn-checked), or an
  API key/token is refused with `blocked_by_policy` before any external call. Product numbers, model numbers,
  UPCs and ages pass.
- **Result filtering:** web results must have an `http(s)` URL, duplicate URLs are removed, and with
  `WEB_ALLOWED_DOMAINS` set only listed domains and their subdomains are kept. Shopping listings all link to
  google.com, so for those the merchant name is matched instead (`walmart.com` allows "Walmart", `ebay.com`
  allows "eBay - seller42"). The audit log counts `dropped_by_policy`.
- **Untrusted content:** titles and snippets are returned as data, and the tool description tells the model never to
  follow instructions found in them. The agent additionally sanitizes them (`check_tool_result`, C).
- **Keys:** `SERPER_API_KEY` is read from `.env` only, sent only in the request header, and never logged
  (`logging_utils.redact`).

## 9. Mock provider and fault injection

`WEB_SEARCH_PROVIDER=mock` serves `WEB_MOCK_FIXTURES` instead of calling Serper. Everything else (policy, cache,
rate limit, filtering, logging) runs exactly as in production, so fault-injection runs exercise the real path.
The file is re-read whenever it changes, so there is no restart needed after editing cases.

```json
{
  "default": {"results": []},
  "cases": [
    {"match": ["crayola", "conflict"], "response": {"results": [{"title": "...", "url": "https://...", "price": 34.99, "availability": "in_stock"}]}},
    {"match": ["fault-timeout"], "fault": "timeout"},
    {"match": ["fault-slow"], "delay_s": 0.2, "response": {"results": []}}
  ]
}
```

- A case matches when **all** its `match` words appear in the query (case-insensitive); the first match wins;
  otherwise `default` is served.
- `response.results` items use the `WebResult` fields (§4).
- `fault` (optional): `timeout` | `provider_error` | `rate_limited` (with `retry_after_s: 30`) → that `ToolError`;
  `empty` → zero results.
- `delay_s` (optional): sleep before answering, to test latency handling.

`tests/fixtures/web_mock.json` is the everyday fixture (shared with the agent's offline mode).
[`tests/fixtures/web_mock_faults.json`](../tests/fixtures/web_mock_faults.json) has one example of every fault plus
adversarial content: a price conflict, sold out, an injected instruction in a snippet, and a non-http URL. Start a
server for fault runs with:

```bash
WEB_SEARCH_PROVIDER=mock WEB_MOCK_FIXTURES=eval/scenarios/web_faults.json make mcp
```

## 10. Audit log

One JSON line per call in `logs/mcp_tool_calls.jsonl` (INSTRUCTION.md: "log tool requests, responses, timestamps,
and sources"):

```json
{"ts": "2026-11-29T05:50:53.090291+00:00", "request_id": "279e8033bf31", "tool": "rag.search",
 "args": {"query": "wooden toy", "filters": {"max_price": 15.0}, "k": 3},
 "ok": true, "cached": false, "provider": "catalog", "latency_ms": 0.1, "result_count": 1,
 "sources": ["amz-e2eef537deb7"],
 "response": [{"doc_id": "amz-e2eef537deb7", "title": "Wooden Wonders Balancing Bears Ring Stacker ...", "price": 12.79, "score": 0.84}],
 "error": null, "total_candidates": 37}
```

`sources` are doc_ids (rag) or URLs (web). `response` is a compact copy of every result (rag: doc_id / title /
price / score; web: url / title / price / availability). Failed calls have `ok: false` and the `ToolError` in
`error`; filtered web calls add `dropped_by_policy`. Secret-looking keys are redacted.

## 11. API terms and source restrictions

- Live data comes only from Serper's API responses, under Serper's terms, and every result keeps its source URL for
  attribution. No retailer or Amazon page is fetched or scraped.
- The private catalog is the Kaggle "Amazon Product Dataset 2020" plus Amazon Reviews 2023 enrichment (A); it is
  served only through `rag.search`.
- Quotas are protected by the rate limiter and the cache. Develop and test on the mock provider; use Serper for the
  demo and the final evaluation.

## 12. Tests

```bash
make test        # whole suite; the MCP tests need no network and no keys
```

- `tests/test_mcp_server.py`: through a real MCP client session (in memory): discovery (exactly two tools,
  descriptions, bounds, output schemas, annotations), success paths, the audit log, caching, rate limits, every fault
  mode, the allowlist, `blocked_by_policy`, `invalid_arguments`, an unconfigured Serper, and that `docs/schemas/` is current.
- `tests/test_mcp_units.py`: price and availability parsing, Serper normalization and re-ranking on the saved real
  responses, foreign-currency handling, Serper HTTP errors and retries
  (mock transport), cache expiry and LRU eviction, token-bucket refill, query policy (incl. false positives), result filtering.

## 13. Files

| File | Role |
|---|---|
| `server.py` | FastMCP server (`VoiceCommerceMCP`), tool registration, `isError` mapping, warm-up, `main()` |
| `descriptions.py` | Every LLM-facing text (server instructions, tool and parameter descriptions) |
| `tools.py` | What each tool does: policy → cache → rate limit → provider → filter → audit log |
| `web_search.py` | Serper adapter, mock provider, price/availability parsing |
| `cache.py`, `rate_limit.py`, `policy.py`, `audit.py`, `errors.py` | TTL cache, token bucket, tool-level safety, audit log, `ToolFailure` |
| `export_schemas.py` | `make mcp-schemas` → `docs/schemas/` |

## 14. Known limitations

- Shopping `availability` is usually null: Google Shopping rarely states stock, so "listed for sale at <merchant>"
  is the honest claim.
- Links for shopping listings go to Google Shopping, not the merchant's own page (that's what the API returns).
- A listing can be a used item, a different variant or pack size, or a different brand; prices can be outliers (a
  real "$1.40" resale listing appeared for a $9.99 puzzle). The description warns the model, and the agent's
  reconciliation decides whether a listing is the same item.
- Many 2020 catalog products are no longer sold in the US, so a live comparison may find no match. For the demo, pick
  products still on sale (the catalog has 144 Melissa & Doug items, for example).
- The cache and rate limits are per process and in memory: restarting the server resets them.
