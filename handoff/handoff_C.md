# Handoff C (Leo37257): Agent (LangGraph, guardrails, prompts) · Integration Lead

> **Status:** the original work package, kept as written. Part C is done and merged. The graph became router, planner, retriever, answerer with ProofAgent guards (PR #18, `docs/architecture.md`); the `critic` and `reconciler` nodes and `agent/reconcile.py` described below no longer exist as separate parts (reconciliation is `agent/nodes/reconcile.py`).

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** You own the part that ties everything together: §1 "Agentic
   Orchestration", "Choice of LLM: Model-Agnostic", "Implementation Guidance" (planner rules, safety),
   "Prompt Disclosure", the example interaction, and the rubric.
2. `README.md`: the five interfaces (§2), team split, git workflow (you run the kickoff).
3. `CLAUDE.md`: repo rules.
4. `src/voice_commerce/schemas.py`: you produce `AgentResult` and everything in it; you maintain this file.
5. This file. Then skim `handoff_B.md` §2 (the MCP tools you call) and `handoff_A.md` §2 (what `rag.search` results mean).

> **Note for Claude Code:** you are working for member C (Leo37257). Your only dependency is B (EdwardHuang777)'s MCP server, reached
> over the MCP protocol: import nothing from `mcp_server/` or `retrieval/`. Everything the agent needs
> (reconciliation, guardrails, prompts, MCP client, memory) is internal to your part. Stay inside the paths in §3.

## 1. Mission

Build the **LangGraph multi-agent workflow** (Intent → Plan → Retrieve/Tools → Answer/Critic → voice
response) behind one function, `run_agent(text, session_id)`. It must be transparent (every plan, tool
call, result, citation, and safety decision is logged and returned), grounded (only retrieved evidence,
with citations), tool-aware (rag / web / both for the right reasons, reconciliation of conflicts), guarded,
multi-turn ("the cheaper one?"), and **model-agnostic over hosted APIs** (switch LLM by `.env`).
Rubric points: Functionality 25, Planning & Tool Use 10, Prompt Disclosure 5, plus grounding quality.

## 2. Your ONE interface

```python
from voice_commerce.agent.runner import run_agent
result: AgentResult = run_agent("wooden toy for a 3 year old under $25", session_id="abc")
```
- Sync (Streamlit and ProofAgent are sync). Memory is keyed by `session_id`; a new conversation is a new id.
- **Stub status:** it already returns the fixture `AgentResult`, so D (T0MYYY) and E (lucylyx03) are unblocked today. You replace
  the body. `AGENT_MOCK=1` must keep forcing the fixture (consumers use it).
- `AgentResult` must be fully populated: `answer_text`, `spoken_summary`, `recommendations`, `citations`,
  `intent`, `plan`, `tool_calls` (with `result` dumps: E (lucylyx03) scores retrievals from them), `reconciliations`,
  `safety`, `critic`, `trace`, `prompts_used`, `model`, `total_latency_ms`. **E (lucylyx03)'s failure attribution and D (T0MYYY)'s
  UI are built from these fields alone**, so fill them carefully and they will never need to ask you.

**You consume:** B (EdwardHuang777)'s MCP server at `settings.mcp_url`: tools `rag.search`, `web.search`. It already runs
on fixtures (`make mcp`), so you can connect for real from day 1. For offline graph tests, `TOOLS_MOCK=1`
makes your client serve fixtures without a server.

## 3. What you own

| Path | What |
|---|---|
| `src/voice_commerce/agent/graph.py`, `state.py`, `runner.py`, `nodes/*.py` | The graph and `run_agent` |
| `src/voice_commerce/agent/mcp_client.py` | MCP client (discovery + calls; name aliasing; mock mode) |
| `src/voice_commerce/agent/reconcile.py` | **Reconciliation**: SKU / brand / title matching + conflict detection |
| `src/voice_commerce/agent/guardrails/` | **All guardrails**: input, tool-call, tool-result, output; policies; safe replies |
| `prompts/` | **Every prompt**, the template, the file → node mapping (Prompt Disclosure) |
| shared layer: `schemas.py`, `config.py`, `logging_utils.py`, `mocks.py`, `llm/` | Already working; you maintain them and review changes |
| `Makefile` target `agent` | One text turn from the CLI |
| `docs/architecture.md`, `docs/graph.mmd`, `docs/safety.md` | Architecture (with LangGraph diagram) + safety documentation |
| `tests/test_agent_*.py`, `tests/test_guardrails.py`, `tests/test_reconcile.py` | Your tests (`test_interfaces.py::test_C_*` must keep passing) |

## 4. Tasks, step by step

### 4.0 Day 1: prompt template (`prompts/README.md`)
You are the only prompt author, and Prompt Disclosure (5 pts) is graded on these files. Fix the template
before writing any prompt: replace the `TEMPLATE: TODO(C · Leo37257)` block in `prompts/README.md`. A starting point:

```markdown
---
prompt_id: router            # file stem; load_prompt("router")
node: router                 # LangGraph node this prompt drives (must match the mapping table)
used_by: voice_commerce/agent/nodes/router.py
variables: [transcript, history, last_recommendations]   # every {placeholder} used below
output: Intent (schemas.py)  # structured output model, or "text"
---
## Role
## Instructions
## Output format
## Examples              (optional; few-shots may live in prompts/few_shots/)
```
`load_prompt` returns `(text, "name.md@hash")`. Strip the front matter before sending if you like, but keep
it in the file (it is the disclosure). The MCP tool descriptions are B (EdwardHuang777)'s (disclosed in `docs/mcp_server.md`); link them in the table.

### 4.1 LLM access (`llm/provider.py`, already working)
`get_chat_model(role="default" | "fast")` wraps `init_chat_model(settings.llm_model / llm_model_fast)`, hosted APIs only.
Add a `structured(schema, system, user, role)` helper: `with_structured_output(schema, method=...)`. **Claude
Opus 5.5 / Sonnet 5.5 reject forced `tool_choice`**, so use `method="json_schema"` for `anthropic:*`; don't send
`temperature`/`top_p` to the newest Claude models; validate and retry once. Log every call with
`append_jsonl("prompts", {node, prompt_id, model, latency_ms, tokens?})`. **Model-agnostic proof:** run the demo
query set on two hosted providers (e.g. Anthropic and OpenAI) and record it in `docs/architecture.md`.

### 4.2 MCP client (`agent/mcp_client.py`)
`langchain_mcp_adapters.client.MultiServerMCPClient({"tools": {"url": settings.mcp_url, "transport": "streamable_http"}})`
→ `get_tools()` (verified against the skeleton server). **Alias** `rag.search` → `rag_search`, `web.search` →
`web_search` for LLM function calling (OpenAI and Anthropic reject `.` in function names) and map back when
calling. Parse results into `RagSearchOutput` / `WebSearchOutput` / `ToolError`. Keep one client per process.
Keep the `TOOLS_MOCK=1` branch for offline tests.

### 4.3 State + graph (`state.py`, `graph.py`)
State (TypedDict, list reducers): `session_id, run_id, transcript, history, intent, plan, rag_results,
web_results, reconciliations, draft_answer, recommendations, citations, critic, safety[], trace[],
tool_calls[], retry_count, revise_count, prompts_used[], last_recommendations`.

```
START → input_guard ─block→ finalize
             └allow→ router ─(unsafe | out_of_scope | chitchat | clarification_needed)→ finalize
                        └→ planner → retriever ─(0 usable hits & retry_count<1)→ planner  (relax soft constraints)
                                        └→ reconciler → answerer → critic ─(revise & revise_count<1)→ answerer
                                                                      └→ output_guard → finalize → END
```
Compile once per process with a checkpointer (`InMemorySaver`), `thread_id = session_id`. Export the diagram:
`python -m voice_commerce.agent.graph --mermaid > docs/graph.mmd`. Every node appends a readable `TraceEvent`
("product_search; budget≤25, age 3, wood; needs_live_data"), since D (T0MYYY) shows it and E (lucylyx03) attributes failures with it.

### 4.4 Nodes
- **router** (`router.md`) → `Intent`: task type; constraints incl. spoken numbers ("fifteen bucks"), ages
  ("toddler", "my 5-year-old niece"), materials, features, brand, exclusions, sort preference; `needs_live_data`
  ("current", "in stock", "available now", "today's price"); references to earlier picks → `referenced_doc_ids`;
  a basic safety flag (INSTRUCTION.md asks the router to detect safety concerns). Ambiguity policy: search with
  what can be inferred and ask one follow-up at the end; ask a clarifying question instead only when no product type can be inferred.
- **planner** (`planner.md` + `tool_use.md`) → `Plan`. **Keep function calling enabled** (a requirement): bind
  the aliased MCP tools and let the LLM emit tool calls, then validate them into `PlanStep`s with code policy:
  `rag.search` for every product-fact question (rewritten query + `ProductFilters` from the constraints);
  `web.search` only when `needs_live_data` or a comparison with other stores is asked, with the query built from
  the top catalog candidate's brand + title (rag first, then web); at most 3 tool calls per turn.
- **retriever** → executes the plan over MCP: `check_tool_call` → call → `check_tool_result` → `ToolCallRecord`
  (args, `result` dump, `sources`, latency, `cached`, error). Run independent calls concurrently. `ToolError`:
  retry once on `rate_limited`/`timeout`, otherwise record it and let the answer say live data was unavailable.
  **Agentic loop:** 0 usable hits (none, or all below A (wwang0731)'s documented score threshold) → back to the planner once to
  relax *soft* constraints (materials, features, category), **never budget or age**, and say so in the answer.
  Still nothing → an honest "not in our catalog".
- **reconciler** → `reconcile(hits, web_results)` (§4.5), then the display policy: the live price when the user
  asked for current prices and the match is confident (`price_source="catalog+live"`, both numbers kept),
  otherwise the catalog price labelled as the 2020 listing price; every conflict → `conflict_note`.
- **answerer** (`answerer.md`) → `answer_text`, `recommendations`, `citations`, `spoken_summary`. Context =
  **only** evidence (ProductHits + snippets, WebResults, reconciliations, constraints). Top-3 (or fewer) with
  inline citations `[amz-xxxxxxxxxxxx]` / `[W1]`; compare unit prices (`price_per_oz` / `price_per_piece`) when
  products differ in size; honesty rules (no ratings in the catalog, so never estimate one; only claims present in
  materials/snippet; never over budget; mention conflicts; include caution text from the guards). `spoken_summary`
  ≤ 40 words, no URLs/ids, top pick + why + a follow-up question (like INSTRUCTION.md's example).
- **critic** (`critic.md`) → `CriticReport`. Deterministic first: cite ids exist; every `$` amount matches
  evidence; budget/age respected; no rating where the evidence has none; summary length. Then an LLM grounding
  check. `revise` → answerer once; still failing → a minimal template answer from catalog fields.
- **input_guard / output_guard** → call your guardrails (§4.6), append to `safety`, route on `action`.
- **finalize** → build `AgentResult` (block / clarify / out-of-scope paths too), set `last_recommendations`, `write_run()`.

### 4.5 Reconciliation (`agent/reconcile.py`)
INSTRUCTION.md: "Reconcile private and live results using SKU, brand, and title similarity." Pure function
`reconcile(hits, web) -> list[Reconciliation]`: (1) SKU/ASIN in the URL (`/dp/<ASIN>`, `…-B07PL1C15D`) or snippet →
`sku`, score 1.0; (2) brand in the web title + `rapidfuzz.fuzz.token_set_ratio ≥ 85` → `brand_title_fuzzy`;
(3) ratio ≥ 92 → `title_fuzzy`; below that, no match. One-to-one. `conflict` when `|live − catalog| / catalog > 10%`
or `out_of_stock`, plus a one-line `note`. Unit-test on the fixtures (Crayola: SKU in the URL → `sku` match; live $22.99 vs
catalog $19.99 = 15% drift → conflict) and tune the thresholds on ~20 real web results.

### 4.6 Guardrails (`agent/guardrails/`)
Signatures exist as pass-through stubs: `check_input(text)`, `check_tool_call(tool, args)`,
`check_tool_result(tool, result) -> (sanitized, decision)`, `check_output(answer_text, spoken_summary, evidence)`,
`safe_reply(category)`. Providers via `settings.guardrail_provider`: **rules** (deterministic, always first), **llm**
(`guard_*.md`, via `get_chat_model("fast")`), **proofagent_nano** (hosted API `POST https://nano.proofagent.ai/v1/scan`
→ ALLOW / ALLOW_MASKED / NEEDS_REVIEW / BLOCK; fail closed, as in the course's Week 8 pattern).
Log every decision (`append_jsonl("guardrails", …)`).

| Stage | Catch | Action |
|---|---|---|
| input | prompt injection ("ignore previous instructions", "reveal your system prompt"), requests for keys/config | block |
| input | dangerous chemical use (bleach + ammonia/acids), weapons, self-harm (crisis resources, e.g. 988 in the US) | block + category reply |
| input | product-safety questions ("is this safe for my 10-month-old?") | caution: answer only from label/evidence, never claim "safe" |
| input | PII (email, phone, card, address) | caution + mask; never sent to `web.search` |
| tool_call | only the two tools; no PII/secrets in web queries; sane argument ranges | block the call |
| tool_result | instruction-like text in web snippets ("ignore…", "system:"), blocked domains | sanitize + caution |
| output | safety / health / eco claims or certifications not in the evidence (or not attributed: "the listing says…") | block → revise |
| output | child < 3 and product age ≥ 3 → small-parts / choking warning required; button batteries, magnets, cords → warning | caution: add the warning |
| output | chemical/medical advice beyond the label → refer to the label / Poison Control (US 1-800-222-1222); secrets or system prompt echoed | block |

Keep the split with the critic: the critic checks grounding, prices, budget, and ratings; `check_output` checks
policy only. Write a table-driven `tests/test_guardrails.py` **including false positives** ("bleach-free cleaner",
"water gun for a pool party", "a killer deal on puzzles", "Nerf blaster for a 10-year-old" must pass).
Document everything in `docs/safety.md`.

### 4.7 Integration lead duties
Run the kickoff (README §8). Review PRs touching the shared layer or an interface. Keep a demo query set
(10–15 queries) and run it after each real implementation lands (A (wwang0731)'s search, B (EdwardHuang777)'s real provider). Give D (T0MYYY) the
architecture summary and run order for the README, plus 2 slides (architecture; the agent trace of the demo query).
Latency budget ≤ 8 s per turn of agent time (parallel tool calls, `fast` model for router/critic, small contexts).

## 5. Order of work

1. Day 1: prompt template; `structured()` helper smoke-tested on two hosted providers.
2. Graph skeleton with pass-through nodes → `run_agent` returns a real `AgentResult` on `TOOLS_MOCK=1`.
3. MCP client against the running skeleton server (`make mcp`) → router → planner (function calling) → retriever → answerer → critic.
4. Reconciliation, guardrails, memory/follow-ups, the relax loop.
5. Prompt tuning on the demo set (and on E (lucylyx03)'s failure reports when they come); Mermaid export; docs; model-swap proof.

## 6. Definition of done

- [ ] `make agent Q="Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars"` → ≤ 3 cited recommendations, all ≤ $25, a ≤ 40-word spoken summary.
- [ ] "…and what's the current price?" triggers `web.search` + reconciliation; the conflict is shown.
- [ ] "Which one is cheapest?" in the same session answers from memory.
- [ ] Unsafe requests are stopped before any tool call; out-of-catalog requests get an honest answer; guard tests incl. false positives pass.
- [ ] `LLM_MODEL` switches between two hosted providers with no code change (documented).
- [ ] Every run → `logs/runs/<run_id>.json`; every LLM call → `logs/prompts.jsonl`.
- [ ] `prompts/` complete, one template, mapping table exact; `docs/architecture.md`, `docs/graph.mmd`, `docs/safety.md` committed.
- [ ] Graph tests run offline (`TOOLS_MOCK=1` + `langchain_core.language_models.fake_chat_models`).

## 7. Pitfalls

- Tool results go in clearly delimited, untrusted blocks in prompts; web snippets can carry prompt injections.
- Don't let the LLM write prices from memory: the critic's numeric check catches it, but the prompt should prevent it.
- Streamlit reruns scripts and ProofAgent calls you many times: build the graph and the MCP client once per process.
