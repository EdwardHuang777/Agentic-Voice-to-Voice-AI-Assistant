# Handoff B (EdwardHuang777): MCP Tool Server (`rag.search` + `web.search`)

> **Status:** the original work package, kept as written. Part B is done and merged: see `docs/mcp_server.md`; `rag.search` calls A's real search, not a stub.

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** §4 "Tool & MCP Layer" is yours; also read "Implementation
   Guidance" (`web.search` / `rag.search`), "Safety" (tool/domain restrictions, secrets), and the rubric
   ("MCP Server: 15 pts: two functional tools, discovery, schemas, caching, and logging").
2. `README.md`: the five interfaces (§2), team split, git workflow.
3. `CLAUDE.md`: repo rules.
4. `src/voice_commerce/schemas.py`: `RagSearchInput/Output`, `ProductFilters`, `WebSearchInput/Output`, `WebResult`, `ToolError`.
5. This file.

> **Note for Claude Code:** you are working for member B (EdwardHuang777). Your only consumer is C (Leo37257)'s agent, and it talks
> to you **only over the MCP protocol** (`tools/list`, `tools/call`): it imports nothing of yours. Your
> only dependency is A (wwang0731)'s `search_products()`. Stay inside the paths in §3.

## 1. Mission

Build **one MCP server exposing exactly two tools**: `rag.search` (the private catalog, through A (wwang0731)'s
`search_products`) and `web.search` (a legitimate search API for current price and availability). It
must have discovery, JSON schemas, rate limiting, TTL caching, source URLs, request/response logging, and
tool/domain restrictions. This is "MCP Server: 15 pts", and the live comparison it enables is a required deliverable.

## 2. Your ONE interface

The MCP server at `settings.mcp_url` (streamable HTTP, default `http://127.0.0.1:8765/mcp`; stdio also supported):

| Tool | Input (JSON schema from the Pydantic model) | Output |
|---|---|---|
| `rag.search` | `query: str`, `filters: ProductFilters`, `k: int` | `RagSearchOutput` (structured content) or `ToolError` |
| `web.search` | `query: str`, `max_results: int`, `mode: "shopping" \| "web"` | `WebSearchOutput` (`{title, url, snippet, price?, availability?, …}`) or `ToolError` |

- **Stub status:** `src/voice_commerce/mcp_server/server.py` **already runs** (`make mcp`): both tools are
  registered, `tools/list` returns input *and* output schemas, `rag.search` calls A (wwang0731)'s stub, and
  `web.search` serves the mock provider. A standard MCP client (`langchain-mcp-adapters`) has been tested
  against it. So C (Leo37257) is unblocked today; you make it production-grade behind the same tool names and schemas.
- Your contract with C (Leo37257) is the tool names, the schemas, and the **tool descriptions** (they are LLM-facing
  text, part of prompt disclosure). Write them well, and dump them in `docs/mcp_server.md`.

**You consume:** `voice_commerce.retrieval.search.search_products(RagSearchInput) -> RagSearchOutput`
(A (wwang0731)'s interface, a fixture stub until A (wwang0731) finishes; nothing changes for you when A (wwang0731)'s real version lands).

## 3. What you own

| Path | What |
|---|---|
| `src/voice_commerce/mcp_server/server.py` | FastMCP server, tool registration + descriptions, transports, startup warm-up |
| `src/voice_commerce/mcp_server/web_search.py` | Provider adapters (serper / tavily / brave / mock) → `WebSearchOutput` |
| `src/voice_commerce/mcp_server/cache.py`, `rate_limit.py`, `logging` | TTL cache, token bucket, audit log |
| `tests/fixtures/web_mock.json` + its **documented format** | Mock provider data. E (lucylyx03) writes fault-injection cases in this format |
| `Makefile` target `mcp` | **The MCP build/run script INSTRUCTION.md requires** |
| `docs/mcp_server.md`, `docs/schemas/*.json` | The MCP README (final deliverable) + exported schemas |
| `tests/test_mcp_*.py` (new) | Your tests (`tests/test_interfaces.py::test_B_*` must keep passing) |
| your section of `config.py` + `.env.example` | `MCP_*`, `WEB_*`, provider keys |

## 4. Tasks, step by step

### 4.1 Server (`server.py`)
- Keep the two tool names exactly (`rag.search`, `web.search`). Dotted names are fine in MCP; C (Leo37257) aliases them for LLM function calling.
- Write the **descriptions for an LLM**: what the tool is for, when to use it vs. the other, what each
  filter means and its units, examples, what an empty result means.
- Validate inputs with the Pydantic models. On bad args, rate limits, provider errors, or timeouts, **return a
  `ToolError`**, never raise: the agent must be able to reason about failures. If FastMCP's typed return gets
  in the way of the union, return a dict and document the union in `docs/mcp_server.md`.
- Streamable HTTP is the default, because the server warms A (wwang0731)'s index once and stays up while the UI, the CLI,
  and ProofAgent connect. Keep stdio working too (Inspector / Claude Desktop demos, tests).
- Warm up at startup (one `search_products` call) and print the URL + tool list.

### 4.2 `web.search` provider (`web_search.py`)
- Dispatch on `settings.web_search_provider`. Recommended: **Serper** (`/shopping` returns listings with price,
  source, rating, and delivery info, which is exactly `price?` and `availability?`; `/search` for organic results).
  Alternatives: Tavily, Brave. Bing's search API is retired.
- **Save one real response per provider** to `tests/fixtures/` (keys scrubbed) and write the normalizer and its
  test against it. Confirm field names from the provider docs, not from memory.
- Normalize to `WebResult`: `title, url, snippet, price` (parse `$21.49` / `21.49 USD`), `price_display`,
  `availability` (`in_stock` / `out_of_stock` / `limited` / None, from fields or snippet keywords), `rating`, `source_domain`.
- 10 s timeout, one retry with backoff on 5xx; 429 → `ToolError("rate_limited", retry_after_s=…)`.
- **Mock provider:** `mock` serves `settings.web_mock_fixtures` (cases matched by query keywords; the format is in
  `tests/fixtures/web_mock.json`). Add **fault modes** a case can request: `"fault": "timeout" | "provider_error" | "empty"`.
  Document the format in `docs/mcp_server.md` § Mock provider. E (lucylyx03) builds fault-injection scenarios from that
  documentation alone (wrong price, out of stock, injected instructions in a snippet, timeouts) by starting your
  server with `WEB_SEARCH_PROVIDER=mock WEB_MOCK_FIXTURES=<E's file>`.

### 4.3 Tool-level safety (yours, inside the server)
- Domain policy: `settings.web_allowed_domain_list` when set; always drop results without a URL or with non-http(s) schemes.
- Query hygiene: reject or strip obvious secrets/PII in `web.search` queries (emails, card numbers, API-key-looking strings) → `ToolError("blocked_by_policy")`.
- **API terms:** use only the search API's own results. **Do not scrape Amazon or retailer pages**. Keep source URLs for attribution; keys only from `.env`.

### 4.4 Cache (`cache.py`)
TTL `settings.web_cache_ttl_s` (spec: 60–300 s; default 180). Key = normalized `(provider, mode, lowercased+collapsed
query, max_results)`. Bounded (e.g. 512 entries), thread-safe; a hit returns the stored output with `cached=True`.
Optionally a long-TTL cache on `rag.search` (deterministic).

### 4.5 Rate limiting (`rate_limit.py`)
Token bucket per tool: `web.search` at `settings.web_rate_limit_per_min` (default 30/min) and under the provider quota;
`rag.search` generous (e.g. 300/min), mainly to show the mechanism. Exhausted → `ToolError("rate_limited", retry_after_s=…)`.
Unit-test with an injected clock.

### 4.6 Audit logging
Every call → one line in `logs/mcp_tool_calls.jsonl` (`logging_utils.append_jsonl("mcp_tool_calls", …)`):
`{ts, request_id, tool, args, ok, cached, provider, latency_ms, result_count, sources: [doc_ids or urls], error}`.
Arguments logged, keys never (`redact`). This is the evidence for "log tool requests, responses, timestamps, and sources".

### 4.7 Discovery, schemas, MCP README
- `python -m voice_commerce.mcp_server.export_schemas` → `docs/schemas/{rag.search,web.search}.{input,output}.json` + a dump of `tools/list`.
- Demo discovery with MCP Inspector (`npx @modelcontextprotocol/inspector`) and save a screenshot.
- `docs/mcp_server.md`: overview, transports, tool discovery output (the full descriptions: this is how they get
  disclosed), schemas + an example call/response per tool, cache, rate limit, log format, tool-level safety, API
  terms, mock provider + fault-mode format, run/test commands. Give D (T0MYYY) the `make mcp` command and the expected
  startup time for the README, plus 1–2 slides (MCP architecture, discovery screenshot).

### 4.8 Tests
Normalizers on saved responses, price/availability parsing, cache TTL, rate limiter, ToolError paths, fault modes,
and an in-process server test with `mcp.shared.memory.create_connected_server_and_client_session` (check the exact
API in the installed SDK) calling both tools on the mock provider.

## 5. Order of work

1. Tool descriptions + ToolError handling + logging on the existing skeleton.
2. Cache + rate limiting.
3. Real provider (save a response → normalizer → tests); one **real live comparison** working.
4. Mock fault modes + documentation for E (lucylyx03); tool-level safety.
5. Schemas export, Inspector screenshot, MCP README, slides.

## 6. Definition of done

- [ ] `make mcp` starts the server from a fresh clone; `tools/list` shows exactly `rag.search` and `web.search` with input + output schemas and good descriptions.
- [ ] Failures come back as `ToolError`, never a crash; a repeated web query within the TTL returns `cached=true`; the limiter trips under a burst.
- [ ] `logs/mcp_tool_calls.jsonl` has one complete line per call, with sources and no secrets.
- [ ] A real web-search provider works (live comparison); the mock provider supports the documented fault modes.
- [ ] `docs/mcp_server.md` + `docs/schemas/` committed; `tests/test_interfaces.py` passes.

## 7. Pitfalls

- Free tiers are small: use the cache and the mock during development, and the real provider for demos and the final eval.
- Web snippets are untrusted text: return them as data, never act on them. The agent sanitizes them too.
- Don't load or warm up anything per request: the server process holds A (wwang0731)'s index.
