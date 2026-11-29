# Architecture

> Owner: **C** (Leo37257). The agent is `agent.runner.run_agent(text, session_id) -> AgentResult`; everything below is internal to it.

## Overview diagram (Voice → ASR → Intent → Planning → RAG/MCP → Grounded Answer → TTS)

```mermaid
flowchart LR
    V[Voice in] --> ASR[ASR · D] --> AG
    subgraph AG["run_agent · C (Leo37257, LangGraph)"]
        direction LR
        G1[input guard] --> R[router: intent + constraints] --> P[planner: function calling] --> RT[retriever] --> RC[reconciler] --> A[answerer] --> CR[critic] --> G2[output guard]
    end
    RT <-- "MCP: rag.search · web.search" --> MCP[MCP server · B]
    MCP --> RAG[(catalog index · A · wwang0731)]
    MCP --> WEB[(live web search)]
    AG --> TTS[spoken_summary → TTS · D] --> O[Voice out]
    AG --> UI[AgentResult → UI + ProofAgent]
```

## LangGraph flow (export of build_graph() as Mermaid)

The exact export is committed as [`docs/graph.mmd`](graph.mmd) (`python -m voice_commerce.agent.graph --mermaid > docs/graph.mmd`).

```
START → input_guard ─block→ finalize
             └allow→ router ─(unsafe | out_of_scope | chitchat | clarification)→ finalize
                        └→ planner → retriever ─(0 usable hits and retry_count < 1)→ planner   (relax soft constraints)
                                        └→ reconciler → answerer → critic ─(revise, once)→ answerer
                                                                      └→ output_guard ─(block, once)→ answerer
                                                                                  └→ finalize → END
```

The graph is compiled once per process with an `InMemorySaver` checkpointer; `thread_id = session_id`.

## State schema

`agent/state.py::AgentState` (a TypedDict). Everything is stored as plain dicts (`model_dump(mode="json")`) so the checkpointer can always serialize it.

| Group | Fields |
|---|---|
| identity / input | `session_id, run_id, started_at, transcript` (original), `query` (PII-masked, what every later node and tool sees) |
| memory (kept between turns) | `history` (list reducer), `last_hits`, `last_recommendations` |
| per turn | `intent, plan, rag_results, web_results, reconciliations, display, draft, recommendations, citations, answer_text, spoken_summary, critic, safety, trace, tool_calls, prompts_used` |
| loop control | `retry_pending, retry_count` (relax once), `revise_count` (critic, once), `guard_revise_count`, `guard_loop` (output guard, once), `relaxed`, `feedback`, `final_kind` |

`runner._turn_input` resets the per-turn fields on every call and leaves the memory fields out, so the checkpointer keeps them.

## Node responsibilities and contracts

| Node | Does | LLM? | Fallback when the LLM is unavailable |
|---|---|---|---|
| `input_guard` | `check_input`; masks PII; a block ends the turn before any tool call | rules (+ optional LLM) | rules only |
| `router` | `Intent`: task, constraints (spoken numbers, ages, materials, exclusions, sort), `needs_live_data`, referenced products, safety flag | `fast` model, `json_schema` | `rules_intent` regex extractor (also fills gaps in the LLM answer) |
| `planner` | Function calling over the aliased MCP tools, then code policy: budget/age always from the router; web only if live data is needed; max 3 calls; web query rebuilt from the top catalog hit. On retry it builds a relaxed plan in code | default model with `bind_tools` | deterministic plan from the constraints |
| `retriever` | `check_tool_call` → MCP call → one retry on `rate_limited`/`timeout` → `check_tool_result` → `ToolCallRecord`; rag calls concurrent, then web; budget and age re-enforced in code | – | – |
| `reconciler` | `reconcile()` + display policy (live price when asked and matched, else the 2020 catalog price; conflict notes) | – | – |
| `answerer` | `AnswerDraft`; prices, citations and `Recommendation` rows are built **in code** from evidence | default model, `json_schema` | template answer from catalog fields |
| `critic` | Deterministic: cited ids exist, every recommendation cited, every `$` amount is in the evidence, budget/age, no invented rating, spoken ≤ 40 words and no ids/URLs. Then an LLM grounding check. `revise` once, then the template answer | `fast` model | deterministic checks only |
| `output_guard` | Policy check (claims, medical advice, secrets); appends required warnings; one revision on `block`, then the template | rules (+ optional LLM) | rules only |
| `finalize` | Builds `AgentResult` for every path, updates memory, writes `logs/runs/<run_id>.json` | – | – |

Every node appends a readable `TraceEvent` (for example `product_search; budget≤25, age 3, wood, eco-friendly [rules]`). D (T0MYYY) renders them; E (lucylyx03) attributes failures with them.

## Conversation memory (multi-turn)

`finalize` stores the recommended `ProductHit`s (`last_hits`) and `Recommendation`s of the turn, plus a `history` entry. On the next turn the router sees them. A `follow_up` such as "Which one is cheapest?" is planned with **no tool calls** and answered from `last_hits`; "…and what's the current price?" makes one `web.search` for the referenced product and reconciles it. A new `session_id` starts a clean conversation.
A follow-up answered from memory (no new `rag.search`) does not overwrite the memory, so "…current price?" followed by "Which one is cheapest?" still compares the products of the first turn.

## Presentation fields (for the UI)

`AgentResult` carries optional fields so the UI does not have to restate the answer in three places. `answer_text` and `spoken_summary` stay the full answer.

| Field | Made by | Notes |
|---|---|---|
| `display` | code (`finalize.choose_display`) | `safety` (blocked), `text` (no recommendations), `single_product`, `comparison` (intent `product_comparison`), `products` |
| `answer_lead`, `follow_up` | LLM (`prompts/answerer.md`); template fallback fills them | The lead is checked like `answer_text`: cited ids exist, every recommendation is cited in text or lead, `$` amounts and ratings must be in the evidence; the LLM grounding check and the output guard read it too |
| `caveats` | code (`finalize.build_caveats`) | price conflict notes, relaxed preferences, live prices unavailable, child-safety warnings |
| `Recommendation.highlights` | code (`answerer.highlights_for`) | up to 2 phrases from `materials` / `age_range`; never LLM text, so nothing can be invented |
| `Recommendation.rating_count` | code | passed through from `ProductHit` |

## Model-agnostic LLM configuration

All model use goes through `llm/provider.py`; the provider is one `.env` line:

```
LLM_MODEL=anthropic:claude-opus-5-5          # or openai:<model>, google_genai:<model>
LLM_MODEL_FAST=anthropic:claude-haiku-5-5    # router + critic (target: ≤ 8 s of agent time per turn)
```

* `structured(schema, system, user, role)` uses `with_structured_output(method="json_schema")` for `anthropic:*` (these models reject a forced `tool_choice`), sends no `temperature`/`top_p`, validates, and retries once.
* The planner keeps **function calling** on: the discovered MCP tools are bound with aliased names (`rag_search`, `web_search`) because OpenAI and Anthropic reject `.` in function names.
* Checked offline: `bind_tools` and `with_structured_output` accept our tool and schema definitions for both `ChatAnthropic` and `ChatOpenAI`.
* **Not yet recorded:** a run of the demo query set on two hosted providers (needs API keys). Fill in the table below when it is done.

| Provider / model | Demo queries run | Pass | Avg agent time | Notes |
|---|---|---|---|---|
| _to fill_ | | | | |

## Logging and observability (runs, prompts, tool calls)

| File | Written by | Content |
|---|---|---|
| `logs/runs/<run_id>.json` | `finalize` | the whole `AgentResult` (plan, tool calls with results, reconciliations, safety, critic, trace) |
| `logs/prompts.jsonl` | `llm/provider.py` | one line per LLM call: node, `prompt_id` (`name.md@hash`), model, latency, ok/attempt |
| `logs/guardrails.jsonl` | `guardrails/audit.py` | one line per `SafetyDecision` |
| `logs/mcp_tool_calls.jsonl` | B (EdwardHuang777)'s server | request/response per MCP call |

## Real-data safeguards (retriever, reconciler, answer)

- **Relevance gate** (`retriever.relevance`): with hybrid scores, a best score below 0.45 means the catalog does not carry the product, so nothing is recommended and the soft-constraint retry is skipped; 0.45 to 0.52 is a "weak match" the answer must say so about. Thresholds are A's calibration (`docs/retrieval_handoff.md`). BM25-only results are never gated, because their scores are not calibrated.
- **Outlier live prices**: a listing priced under 40% or over 300% of the catalog price is not used as the live price (resale, parts, bundles).
- **Live listing wording**: the store name (`merchant`) is shown in the citation title; "in stock" is only said or allowed when a listing states `in_stock` (the critic checks this); when the search worked but no listing matched, a caveat says the 2020 catalog price is shown.
- Only a `rate_limited` `web.search` error is retried by the agent; the server already retries a slow provider once.

## Reconciliation (SKU / brand / title similarity, conflict thresholds, price display policy)

`agent/reconcile.py::reconcile(hits, web)` is a pure function; one `Reconciliation` per catalog hit, one-to-one.

1. **SKU**: an ASIN in the URL (`/dp/<ASIN>`, `…-B07PL1C15D`), title or snippet equals the catalog `sku` → `sku`, score 1.0.
2. **Brand + title**: the brand appears in the web title/snippet and `rapidfuzz.token_set_ratio` ≥ 80 → `brand_title_fuzzy`.
3. **Title only**: ratio ≥ 92 → `title_fuzzy`. Below that: `none`.

`conflict` = `|live − catalog| / catalog > 10 %` or `out_of_stock`, with a one-line `note`.

Display policy: if the user asked for live data **and** the match is confident, show the live price (`price_source="catalog+live"`, both numbers kept); otherwise the catalog price, always labelled "2020 catalog price". Every conflict is shown to the user.

Example (fixtures): Crayola matches by SKU from the URL; live $22.99 vs catalog $19.99 = 15 % → conflict, shown as "$22.99 online now [W1] (live price $22.99 is 15% higher than the 2020 catalog price $19.99)".

Threshold note: the brief says 85 for brand + title. The long catalog title vs the short web title of the small-foot fixture scores 81, so the default is 80 (`BRAND_TITLE_MIN`). It still has to be tuned on real web results once B (EdwardHuang777)'s live provider is connected.

## Guardrails wiring (see docs/safety.md)

`input_guard` and `output_guard` are graph nodes; `check_tool_call` / `check_tool_result` wrap every MCP call inside the retriever. All decisions are appended to `AgentResult.safety` and `logs/guardrails.jsonl`.

## Known limitations

* The catalog is a 2020 Amazon snapshot: no ratings, reviews or ingredients, so the agent never states them; 67 % of it is toys, so cleaning products are an out-of-catalog case.
* The router, planner, answerer and critic LLM paths have been tested with fake models and checked offline for schema compatibility, but not yet against a live hosted model in this repo (no keys in the build environment). Every node has a deterministic fallback, so the agent still answers if the LLM fails.
* Retrieval-quality handling that depends on A (wwang0731)'s real index is not done: there is no "all hits below A (wwang0731)'s score threshold" test yet (only "no hits after the hard constraints").
* The reconciliation thresholds are tuned on fixtures only.
* `GUARDRAIL_PROVIDER=llm` is implemented for the input stage only; `proofagent_nano` is not implemented (falls back to rules).
