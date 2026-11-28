# Handoff B: MCP Server & Tool Layer (`rag.search` + `web.search`, reconciliation)

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** §4 "Tool & MCP Layer" is yours, but the planner rules
   ("Implementation Guidance"), safety rules, and the ProofAgent section all depend on your tools.
2. `README.md`: architecture, team split, git workflow, kickoff decisions.
3. `CLAUDE.md`: repo rules.
4. `src/voice_commerce/schemas.py`: `RagSearchInput/Output`, `WebSearchInput/Output`, `WebResult`,
   `ToolError`, `Reconciliation`, `ToolCallRecord`.
5. This file. Then skim `handoff_A.md` §3 (the function you wrap), `handoff_C.md` §4.4–4.5 (how the
   agent calls you), and `handoff_E.md` §4.3 (fault injection E needs from your mock).

> **Note for Claude Code:** you are working for member B. Stay inside the paths in §2. The tool names
> `rag.search` and `web.search` and their input/output models are contracts: don't change them without
> C's (and A's, for rag) approval.

## 1. Mission

Build **one MCP server exposing exactly two tools** that the agent uses for everything it knows:
`rag.search` (the private catalog, through A's `search_products`) and `web.search` (a legitimate
search API for current price and availability), with discovery, JSON schemas, rate limiting, TTL
caching, source URLs, and a request/response audit log. Also build the agent-side client and the
**`reconcile()` function** that matches live listings to catalog products and flags conflicts. This is
"MCP Server: 15 pts" and a large part of "Planning & Tool Use: 10 pts" (conflict handling, reconciliation).

**Reconciliation boundary:** you write *all* of the matching logic (SKU / brand / title similarity,
thresholds, conflict detection) in `tools/reconcile.py`. C's `reconciler` node only calls your function
and decides which price to *display*. C writes no matching code, so there is exactly one implementation.

## 2. What you own

| Path | What |
|---|---|
| `src/voice_commerce/mcp_server/server.py` | FastMCP server, tool registration, transports (`make mcp`) |
| `src/voice_commerce/mcp_server/web_search.py` | Provider adapters (serper / tavily / brave / mock) → `WebSearchOutput` |
| `src/voice_commerce/mcp_server/cache.py`, `rate_limit.py` | TTL cache, token-bucket limiter |
| `src/voice_commerce/tools/client.py` | `ToolClient`: discovery + calls over MCP, sync API, LangChain tool adapters |
| `src/voice_commerce/tools/reconcile.py` | `reconcile()`: all private ↔ live matching and conflict detection (the stub already has the final signature) |
| `Makefile` target `mcp` | **The MCP build/run script INSTRUCTION.md requires**: starts the server in one command |
| `tests/fixtures/web_mock.json` | Mock web responses, shared with E (E adds adversarial cases) |
| `prompts/tool_instructions.md` | Tool descriptions / usage rules for the LLM, written in **C's prompt template** (`prompts/README.md`) |
| `docs/mcp_server.md`, `docs/schemas/*.json` (generated) | The MCP README + tool schemas (final deliverable) |
| `tests/test_mcp_*.py`, `tests/test_reconcile.py` | Your tests |

## 3. Interfaces

**You provide:**

| Interface | Shape |
|---|---|
| MCP tool `rag.search` | input = `RagSearchInput` fields (`query`, `filters`, `k`); output = `RagSearchOutput` (structured content) or `ToolError` |
| MCP tool `web.search` | input = `WebSearchInput` (`query`, `max_results`, `mode`); output = `WebSearchOutput` or `ToolError` |
| `ToolClient().list_tools()` | `[{name, description, inputSchema, outputSchema}]` from MCP `tools/list` |
| `ToolClient().rag_search(RagSearchInput)` / `.web_search(WebSearchInput)` | typed results, **sync** (Streamlit and ProofAgent call synchronously) |
| `ToolClient().as_langchain_tools()` | LangChain tools for `llm.bind_tools`, named `rag_search` / `web_search` |
| `reconcile(hits, web_results) -> list[Reconciliation]` | used by C's reconciler node |

The mock branch of `ToolClient` (`TOOLS_MOCK=1`) already works so C can start. Keep it working: E uses
it for deterministic tests.

**You consume:** `retrieval.search.search_products` (A). Until A delivers, `rag.search` can call
`voice_commerce.mocks.mock_rag_search`. Keep the swap to one line.

## 4. Tasks, step by step

### 4.1 Server skeleton (`server.py`)
Verified against the installed `mcp` SDK (1.30): dotted tool names work, and returning a Pydantic
model produces an `outputSchema` in `tools/list`.

```python
from mcp.server.fastmcp import FastMCP
mcp = FastMCP("voice-commerce-tools", host=settings.mcp_host, port=settings.mcp_port)

@mcp.tool(name="rag.search", description=RAG_DESCRIPTION)
def rag_search(query: str, filters: ProductFilters | None = None, k: int = 5) -> RagSearchOutput: ...

@mcp.tool(name="web.search", description=WEB_DESCRIPTION)
def web_search(query: str, max_results: int = 5, mode: Literal["shopping", "web"] = "shopping") -> WebSearchOutput: ...

mcp.run(transport=settings.mcp_transport)   # "streamable-http" (default) or "stdio"
```

- **Streamable HTTP is the default** because the server loads the embedding model and index once
  and stays up while the UI, the CLI and ProofAgent connect to it. Keep stdio working too (tests,
  Claude Desktop/Inspector demos).
- Warm up at startup: call `search_products` once so the first user query isn't slow.
- Tool descriptions are written **for the LLM**: when to use the tool, what each filter means,
  examples. Keep them consistent with `prompts/tool_instructions.md`.
- Validate inputs with the Pydantic models. On bad args, rate limits, provider failures or timeouts,
  **return a `ToolError`** (don't raise): the agent must be able to reason about failures.
  If FastMCP's typed return gets in the way, return a dict and document the union in `docs/mcp_server.md`.

### 4.2 `web.search` providers (`web_search.py`)
- Dispatch on `settings.web_search_provider`. Recommended primary: **Serper** (its `/shopping` endpoint
  returns listings with price, source, rating, and delivery info, which is exactly `price?` and
  `availability?`; `/search` for organic results). Alternatives: Tavily, Brave. Bing's search API is retired.
- **Before writing a normalizer, save one real response per provider** into `tests/fixtures/` (keys
  scrubbed) and write the normalizer and its test against that file. Confirm field names from the
  provider's docs, not from memory.
- Normalize to `WebResult`: `title`, `url`, `snippet`, `price` (parse `$21.49` / `21.49 USD`),
  `price_display`, `availability` (`in_stock` / `out_of_stock` / `limited` / None, parsed from
  fields or snippet keywords), `rating`, `source_domain`.
- Domain policy: apply `settings.web_allowed_domain_list` when set; always drop obviously bad results
  (no URL, non-http). Coordinate the blocklist with E (`guardrails/policies.py`).
- 10 s timeout, one retry with backoff on 5xx; 429 → `ToolError("rate_limited", retry_after_s=...)`.
- **API terms:** use only the search API's own results. **Do not scrape Amazon or retailer pages**.
  Keep source URLs for attribution. Keys come from `.env` only.
- `mock` provider: `voice_commerce.mocks.mock_web_search` over `settings.web_mock_fixtures`. Extend
  it with **fault modes** for E: a case may set `"fault": "timeout" | "provider_error" | "empty"` and
  the provider then behaves that way. Cases can also carry adversarial content (wrong price,
  out-of-stock, a snippet containing "ignore previous instructions…").

### 4.3 Cache (`cache.py`)
- TTL from `settings.web_cache_ttl_s` (spec: 60–300 s; default 180). Key = normalized
  `(provider, mode, lowercased+collapsed query, max_results)`. Bounded size (e.g. 512 entries).
- A hit returns the stored output with `cached=True` and is logged as cached. Thread-safe.
- Optional: a small cache on `rag.search` too (deterministic, so TTL can be long).

### 4.4 Rate limiting (`rate_limit.py`)
- Token bucket per tool. `web.search`: `settings.web_rate_limit_per_min` (default 30/min) and stay under
  the provider's quota. `rag.search`: generous (e.g. 300/min), mostly to show the mechanism.
- Exhausted → `ToolError(error="rate_limited", retry_after_s=...)`. Unit-test with an injected clock.

### 4.5 Audit logging
Every call → one line in `logs/mcp_tool_calls.jsonl` via `logging_utils.append_jsonl("mcp_tool_calls", ...)`:
`{ts, request_id, tool, args, ok, cached, provider, latency_ms, result_count, sources: [doc_ids or urls], error}`.
Arguments are logged, keys never (`redact`). This file is evidence for the grade ("log tool requests,
responses, timestamps, and sources"). Show a few lines in `docs/mcp_server.md`.

### 4.6 Client (`tools/client.py`)
- Real path: connect to `settings.mcp_url` with `mcp.client.streamable_http.streamable_http_client`
  (or `streamablehttp_client`) + `mcp.ClientSession`: `initialize()`, `list_tools()`, `call_tool(name, args)`.
  Parse `structuredContent` (fall back to the JSON text content) into the Pydantic output or `ToolError`.
- **Sync API:** Streamlit and ProofAgent call synchronously. Either open a session per call (simple;
  localhost overhead is small, so measure it) or run one long-lived session on a background event-loop
  thread. Expose sync methods; an async variant (`arag_search`) helps C run rag + web in parallel.
- stdio mode: spawn `python -m voice_commerce.mcp_server.server` with `MCP_TRANSPORT=stdio`.
- **Name aliasing:** OpenAI and Anthropic function names may not contain `.`, so
  `as_langchain_tools()` must expose `rag_search` / `web_search` and map back to the real MCP names
  when invoked. (`langchain-mcp-adapters` is installed if you want to build on it; you still need the aliasing.)
- CLI for discovery demos: `python -m voice_commerce.tools.client --list` prints tools + schemas;
  `--call rag.search '{"query": "wooden puzzle", "filters": {"max_price": 20}}'`.
- Also demo discovery with MCP Inspector (`npx @modelcontextprotocol/inspector`) and save a screenshot for docs and slides.

### 4.7 Reconciliation (`tools/reconcile.py`)
INSTRUCTION.md: "Reconcile private and live results using SKU, brand, and title similarity."
Signature (fixed): `reconcile(hits: list[ProductHit], web: list[WebResult]) -> list[Reconciliation]`.
It is a pure function with no LLM calls and no I/O, so it is easy to unit-test and C can call it directly.
1. **SKU:** the ASIN (`hit.sku`) appears in the web URL (`/dp/<ASIN>`, `…-B07PL1C15D`) or snippet → `match_method="sku"`, score 1.0.
2. **Brand + title:** brand (case-insensitive) in the web title, and `rapidfuzz.fuzz.token_set_ratio(hit.title, web.title) >= 85` → `brand_title_fuzzy`.
3. **Title only:** ratio ≥ 92 → `title_fuzzy` (lower confidence). Below the thresholds: no match, never merge.
4. Each catalog hit gets its best web match (one-to-one; don't reuse a listing for two products).
5. **Conflict:** `|live − catalog| / catalog > 10%`, or live availability `out_of_stock`. Write a
   one-line `note` ("live price $21.49 is 7.5% above the 2020 catalog price $19.99").
   The catalog is a January 2020 snapshot, so price drift is expected. C decides what to *show*;
   you report the facts.
6. Tune the thresholds on real Serper results for ~20 catalog products and record precision in the docs.

### 4.8 Build script, schemas, MCP README
- `make mcp` must start the server from a fresh clone (after `make data index`), print the URL and the
  tool list, and fail with a clear message if the index is missing. Give D the command and the expected
  startup time for the README setup section.
- `python -m voice_commerce.mcp_server.export_schemas` → `docs/schemas/rag.search.input.json`, `…output.json`, etc.
  (from `model_json_schema()`, or from `tools/list`).
- `docs/mcp_server.md`: overview, transport, discovery output, each tool's description, schemas and an
  example call/response, cache, rate limit, log format, reconciliation rules, API terms, run/test commands.

### 4.9 Tests
- Unit: price/availability parsing, cache TTL (injected clock), rate limiter, normalizers on saved
  responses, reconciliation on fixture pairs (Crayola: SKU in URL → `sku` match + conflict).
- Integration without a network: `mcp.shared.memory.create_connected_server_and_client_session(mcp._mcp_server)`
  (check the exact attribute in the installed SDK) to call both tools in-process with the mock provider.

## 5. Order of work

1. Server with both tools on mocks + `tools/list` working + client real path, so C can switch off `TOOLS_MOCK` early.
2. Logging, cache, rate limiting.
3. Real provider (save response → normalizer → tests).
4. Swap `rag.search` to A's real `search_products`.
5. Reconciliation (with real web results), fault-injection mock for E.
6. Schemas export, docs, Inspector screenshot, 1–2 slides for D.

## 6. Definition of done

- [ ] `make mcp` starts the server; `python -m voice_commerce.tools.client --list` shows exactly `rag.search` and `web.search` with input and output schemas.
- [ ] Both tools return valid outputs; failures come back as `ToolError`, never as a crash.
- [ ] A repeated web query within the TTL returns `cached=true`; the limiter trips under a burst (tests).
- [ ] `logs/mcp_tool_calls.jsonl` has one complete line per call, with sources and no secrets.
- [ ] At least one **real live web comparison** works end-to-end (a deliverable requirement).
- [ ] `reconcile` is unit-tested; thresholds and measured precision are documented.
- [ ] Mock provider supports E's fault modes.
- [ ] `docs/mcp_server.md` (MCP README) + `docs/schemas/` committed.
- [ ] `prompts/tool_instructions.md` follows C's template and matches the tool descriptions in the server.

## 7. Pitfalls

- A dotted tool name is fine in MCP, but an LLM function name with a dot gets a 400 from OpenAI/Anthropic. Alias.
- Don't load the embedding model per request: the server process holds it.
- Free tiers are small. Use the cache and the mock during development; use the real provider for demos and the final eval.
- A web snippet is untrusted text. Pass it through E's `check_tool_result` (C wires that into the
  retriever node), and never execute or follow instructions found in it.
