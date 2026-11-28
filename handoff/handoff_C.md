# Handoff C: Agent Orchestration (LangGraph) · Integration Lead

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** You own the part that ties every other section together:
   §1 "Agentic Orchestration", "Choice of LLM: Model-Agnostic", "Implementation Guidance" (planner
   rules), "Prompt Disclosure", and the example interaction.
2. `README.md`: architecture, team split, git workflow, kickoff decisions (you run the kickoff).
3. `CLAUDE.md`: repo rules.
4. `src/voice_commerce/schemas.py`: you are the **gatekeeper** of this file. Every model in §3
   ("Agent internals") is yours to produce.
5. This file. Then read the "Interfaces" sections (§3) of **all four** other handoffs: you consume A
   (filter semantics), B (`ToolClient`, `reconcile`), and E (guards), and you produce for D and E (`run_agent`).

> **Note for Claude Code:** you are working for member C. Stay inside the paths in §2. As integration
> lead you review contract changes, but you implement other members' components only when they ask.

## 1. Mission

Build the **LangGraph multi-agent workflow** (Intent → Plan → Retrieve/Tools → Answer/Critic → voice
response) behind one function, `run_agent(text, session_id) -> AgentResult`. It must be transparent
(every plan, tool call, result and citation is logged and shown), grounded (only retrieved evidence,
with citations), tool-aware (picks rag / web / both for the right reasons), multi-turn ("the cheaper
one?"), and **model-agnostic** (switch LLM by `.env`). You are also the **integration lead**: you keep
`main` green and make the five parts work as one system.

Rubric points you drive: Functionality 25 (multi-agent routing, citations), Planning & Tool Use 10,
Prompt Disclosure 5, and a share of Agentic RAG Quality (grounded recommendations).

## 2. What you own

| Path | What |
|---|---|
| `src/voice_commerce/agent/state.py`, `graph.py`, `runner.py`, `nodes/*.py` | The graph |
| `src/voice_commerce/llm/provider.py`, `llm/prompts.py` | LLM factory + prompt loader (loader already written) |
| `src/voice_commerce/config.py`, `schemas.py` | Shared; you review every change |
| `prompts/README.md` | **The prompt template** (first hour, §4.0) + the file → node mapping table |
| `prompts/system.md, router.md, planner.md, answerer.md, critic.md, few_shots/` | Agent prompts (B writes `tool_instructions.md`, E writes `guard_*.md`, both in your template) |
| `docs/architecture.md`, `docs/graph.mmd` (generated) | Architecture doc + LangGraph diagram |
| `Makefile` target `agent` | One text turn from the CLI |
| `tests/test_agent_*.py` | Node-level and graph-level tests (with `TOOLS_MOCK=1` and a fake LLM) |

`README.md` and `.env.example` belong to **D**. Send D the architecture summary and the run order for
the README; add your own settings to `config.py` + `.env.example` in the same PR.

## 3. Interfaces

**You provide** (to D's UI and pipeline, and E's evaluation):

```python
from voice_commerce.agent.runner import run_agent, reset_session
result: AgentResult = run_agent("wooden toy for a 3 year old under $25", session_id="abc")
reset_session("abc")
```
- Synchronous (Streamlit and ProofAgent are sync); internally `asyncio.run(graph.ainvoke(...))` or a
  shared loop. Thread-safe per session.
- `AgentResult` must be fully populated: `answer_text`, `spoken_summary`, `recommendations`,
  `citations`, `intent`, `plan`, `tool_calls` (with `result` dumps so E can score retrievals),
  `reconciliations`, `safety`, `critic`, `trace`, `prompts_used`, `model`, `total_latency_ms`.
- `AGENT_MOCK=1` already returns the fixture. Keep that branch.

**You consume:**

| From | What | Until ready, use |
|---|---|---|
| B | `ToolClient().rag_search / web_search / list_tools / as_langchain_tools` | `TOOLS_MOCK=1` (works now) |
| B | `voice_commerce.tools.reconcile.reconcile(hits, web) -> list[Reconciliation]` | the stub already has the final signature and returns `[]`, so import it directly |
| A | `ProductFilters` semantics (inclusive bounds, unknown age, relevance threshold for "not in catalog") | fixtures |
| E | `from voice_commerce.guardrails import check_input, check_tool_call, check_tool_result, check_output, safe_reply` → `SafetyDecision` | already exported as pass-through stubs with final signatures (`action="allow"`, `provider="stub"`), so import them directly and **never write your own** |

### 3.1 What you wire vs. what you write

| Topic | You (C) | Not you |
|---|---|---|
| Reconciliation | The `reconciler` node: call `reconcile()`, then apply the **display policy** (which price to show, the `price_source`, when to attach `conflict_note`) | Any matching logic (SKU / brand / title similarity, thresholds, conflict detection): **B only** |
| Guardrails | The `input_guard` / `output_guard` nodes and the tool checks inside `retriever`: call E's functions, **route on `SafetyDecision.action`**, store every decision in `AgentResult.safety`; on `block`, reply with `decision.safe_reply or safe_reply(decision.category)` | Any safety rule, keyword list, or reply wording: **E only**. The router's `safety_flag` (INSTRUCTION.md asks the router to detect safety concerns) also routes to `safe_reply(category)`, and the category list in `router.md` comes from E's `guardrails/policies.py` |
| Prompts | The template, the mapping table, the agent prompts, and **accountability for Prompt Disclosure** | The content of `tool_instructions.md` (B) and `guard_*.md` (E), which you review for template conformance |
| Answer checks | The **critic**: quality and grounding (cited ids exist, prices match evidence, budget/age respected, no invented rating, every factual statement supported) | E's **output guard**: policy only (safety / health / eco claims and certifications, dangerous advice, required child-safety warnings, secrets/PII). Neither re-implements the other's checks |

## 4. Tasks, step by step

### 4.0 First hour: publish the prompt template (`prompts/README.md`)
Three people write prompts (you, B, and E), but Prompt Disclosure (5 pts) is graded on you, so fix
the format before anyone writes one. Replace the `TEMPLATE: TODO(C)` block in `prompts/README.md`
with the final template, push it to `main` on day 1, and tell B and E. A starting point you can adapt:

```markdown
---
prompt_id: router            # file stem; load_prompt("router")
node: router                 # LangGraph node or tool this prompt drives (must match prompts/README.md)
author: C
used_by: voice_commerce/agent/nodes/router.py
variables: [transcript, history, last_recommendations]   # every {placeholder} used below
output: Intent (schemas.py)  # structured output model, or "text"
---
## Role
## Instructions
## Output format
## Examples              (optional; few-shots may live in prompts/few_shots/)
```
`load_prompt` returns the whole file. Strip the front matter before sending if you prefer, but keep it
in the file because it is the disclosure. Update the mapping table whenever a prompt is added.

### 4.1 LLM factory (`llm/provider.py`)
- `get_chat_model(role="default")` → `langchain.chat_models.init_chat_model(settings.llm_model, ...)`.
  `role in {"router", "critic"}` uses `settings.llm_model_fast` when set (cheaper and faster).
  `settings.llm_base_url` supports OpenAI-compatible local servers.
- `structured(schema, system, user, role)` helper: `llm.with_structured_output(schema, method=...)`.
  **Claude Opus 5.5 / Sonnet 5.5 reject forced `tool_choice`**, so use `method="json_schema"` for
  `anthropic:*` (supported by the installed `langchain-anthropic`). Don't send `temperature`/`top_p`
  to the newest Claude models. For small local models, use JSON-schema-constrained output (Ollama
  `format=` / LM Studio `response_format`) and a validation-retry. The Week 8 in-class medical
  assistant `llm.py` shows the pattern.
- Log every LLM call: `append_jsonl("prompts", {node, prompt_id, model, latency_ms, input_tokens?, output_tokens?})`.
- **Model-agnostic proof:** before the final, run the demo query set with two providers (e.g. one
  hosted + one local Ollama model) and record the results in `docs/architecture.md`.

### 4.2 State (`agent/state.py`)
A `TypedDict` with reducers where lists accumulate: `session_id, run_id, transcript, history`
(previous turns: user text + recommendations), `intent, plan, rag_results, web_results,
reconciliations, draft_answer, recommendations, citations, critic, safety (list), trace (list),
tool_calls (list), retry_count, revise_count, prompts_used (list), last_recommendations`.

### 4.3 Graph (`agent/graph.py`)

```
START → input_guard ─block→ finalize
             └allow→ router ─(unsafe | out_of_scope | chitchat | clarification_needed)→ finalize
                        └→ planner → retriever ─(0 usable hits & retry_count<1)→ planner  (relax non-hard constraints)
                                        └→ reconciler → answerer → critic ─(revise & revise_count<1)→ answerer
                                                                      └→ output_guard → finalize → END
```
- Compile with a checkpointer (`InMemorySaver`), `thread_id = session_id`, so memory works across turns.
- `python -m voice_commerce.agent.graph --mermaid > docs/graph.mmd` (`graph.get_graph().draw_mermaid()`) for `docs/architecture.md`.
- Every node appends a `TraceEvent(node, latency_ms, summary, data)`. The UI step log and E's failure
  attribution are built from it, so write summaries a human can read
  ("product_search; budget≤25, age 3, wood; needs_live_data").

### 4.4 Nodes (`agent/nodes/`)

**router** (`prompts/router.md`) → `Intent`
- Task type, constraints (budget incl. spoken numbers: "fifteen bucks", "under twenty"; age incl.
  "toddler", "my 5-year-old niece"; materials; features like eco-friendly/STEM; brand; exclusions;
  sort preference), `needs_live_data` ("current", "latest", "in stock", "available now", "today's
  price", "cheaper anywhere?"), references to earlier recommendations ("the second one", "the cheaper one")
  → `referenced_doc_ids` from `last_recommendations`.
- **Ambiguity policy:** if a product type can be inferred, search with what you have and ask *one*
  follow-up at the end of the answer. Ask a clarification question instead of searching only when no
  product type can be inferred ("I need something"). ProofAgent and E's suite test both.
- Basic safety flag (E's input guard runs first; the router still marks `unsafe` / `out_of_scope`, using
  the category names from E's `guardrails/policies.py`, and the graph replies with `safe_reply(category)`).

**planner** (`prompts/planner.md`) → `Plan`. **Keep tool/function calling enabled** (a requirement):
bind `ToolClient().as_langchain_tools()` and let the LLM emit tool calls, then convert and validate
them into `PlanStep`s with code-enforced policy:
- `rag.search` for every product-fact question; the planner writes a rewritten retrieval query + `ProductFilters` from the constraints.
- `web.search` only when `needs_live_data`, or when the user asks to compare with "other stores" /
  "current". Build the query from the top catalog candidate's brand + title so B's reconciliation
  can match it (that needs a rag-first, web-second sequence, or a 2-stage plan).
- Max 3 tool calls per turn. Comparison criteria come from the constraints (price, unit price, materials, age range).
- Planner prompt must state INSTRUCTION.md's rule verbatim in spirit: prefer `rag.search` for private product facts.

**retriever** → executes the plan via `ToolClient`
- For each step: `check_tool_call` (E) → call → `check_tool_result` (E) → `ToolCallRecord` (with
  `result` = JSON dump, `sources`, latency, `cached`, error). Run independent steps concurrently.
- On `ToolError`: retry once if `rate_limited`/`timeout`; otherwise record and continue (the answer
  must then say live data was unavailable, not pretend).
- **Agentic loop:** if rag returns 0 usable hits (none, or all below A's relevance threshold), go back
  to the planner **once** to relax *soft* constraints (materials/features/category), never the budget
  or the age, and record the relaxation so the answer says so ("No wooden options under $25; here are
  the closest non-wooden ones"). Still nothing → honest "not in our catalog" answer, optionally
  offering live web results clearly labelled as unverified.

**reconciler** → calls B's `reconcile(hits, web_results)` and writes **no matching code** (§3.1).
Your part is only the display policy: show the live price when the
user asked for current prices and a confident match exists (`price_source="catalog+live"`, keep both
numbers), otherwise the catalog price labelled as the 2020 listing price. Every conflict → `conflict_note`.

**answerer** (`prompts/answerer.md`) → `answer_text`, `recommendations`, `citations`, `spoken_summary`
- Context = **only** the evidence: `ProductHit` fields + snippets, `WebResult`s, reconciliations,
  constraints. No free-form world knowledge about products.
- Top-3 (or fewer if fewer qualify), ranked by fit to constraints then `sort_preference`. Each factual
  claim carries an inline citation: `[amz-xxxxxxxxxxxx]` for catalog, `[W1]`… for web. `Citation`
  objects map cite ids to doc ids/URLs.
- Honesty rules: the catalog has **no ratings**: say so if asked, never estimate one; only claim
  materials/eco/safety properties present in `materials` or the snippet; never exceed the budget;
  mention conflicts.
- `spoken_summary`: ≤ 40 words (~15 s), no URLs or ids, the top pick + why + a follow-up question, matching
  the example in INSTRUCTION.md. D's TTS enforces the time limit, so produce short text in the first place.

**critic** (`prompts/critic.md`) → `CriticReport`
- Deterministic checks first (cheap, reliable, and they make great eval evidence): every cite id exists
  in the evidence; every `$` amount in `answer_text` matches an evidence price; every recommendation
  meets the budget/age filters; no rating on a product whose evidence has none; spoken summary length.
- Then an LLM grounding check for unsupported claims. `revise` → back to answerer once with the issues
  listed; still failing → fall back to a minimal template answer built from catalog fields only.

**input_guard / output_guard** → thin nodes: call E's `check_input(text)` /
`check_output(answer_text, spoken_summary, evidence)`, append the decision to `safety`, route on
`action` (`block` → finalize with the safe reply; `caution` → continue, and the answerer adds E's
caution text). Same pattern for `check_tool_call` / `check_tool_result` inside the retriever.
**finalize** → build `AgentResult`, set `last_recommendations`, `logging_utils.write_run(result)`.
Block/clarify/out-of-scope paths still produce a complete `AgentResult` (empty recommendations, a
`spoken_summary`, and safety entries).

### 4.5 Prompts (`prompts/`): the Prompt Disclosure deliverable (5 pts)
- Write `system.md, router.md, planner.md, answerer.md, critic.md` (few-shots in `few_shots/` if used),
  all in your template. B writes `tool_instructions.md` and E writes `guard_*.md` in the same template;
  you review both for conformance. Load with `load_prompt(name)`; append the returned `name@hash`
  to `prompts_used`. **No prompt strings in Python.**
- Keep `prompts/README.md`'s table exact: file → node → purpose. Include few-shot examples there if you use them.

### 4.6 Runner + CLI (`agent/runner.py`)
- `run_agent`, `reset_session`; `make agent Q="..."` prints the answer, the spoken summary, the tool
  calls and the trace. Add `--json` to dump the full `AgentResult`.

### 4.7 Integration lead duties
- Run the kickoff (README §8 decisions). D owns `README.md`; give D the architecture summary, run order and any setup gotchas.
- Review every PR that touches `schemas.py`, `config.py`, or a cross-module signature.
- Keep a **demo query set** (10–15 queries, with D and E) and run it after every integration
  (`make agent` loop or E's scenario runner). Watch for regressions.
- Integration order: (1) graph on `TOOLS_MOCK=1` + pass-through guards → (2) real MCP + A's index →
  (3) E's real guards → (4) D's voice pipeline/UI → (5) ProofAgent runs (E).
- Latency budget: aim for ≤ 8 s agent time per turn on the default model (parallel tool calls, fast
  model for router/critic, small contexts). Report per-node latency from `trace`.

### 4.8 Documentation
`docs/architecture.md` (all sections, with the Mermaid graph and the state schema), the architecture
summary + run order for D's README, and 2 slides for D (architecture, agent trace of the demo query).

## 5. Order of work

1. Hour 1: **prompt template** in `prompts/README.md`, pushed and announced to B and E (§4.0).
2. Day 1: kickoff, LLM factory + `structured()` smoke test on ≥ 2 providers.
3. Graph skeleton with all nodes as simple pass-throughs, with E's guard stubs and B's `reconcile` stub
   already wired → `run_agent` returns a real `AgentResult` on mocks.
4. Router + planner prompts (with tool calling) → retriever on `TOOLS_MOCK=1` → answerer → critic.
5. Memory / follow-ups; agentic relax loop; reconciler display policy.
6. Switch to real MCP; as E's and B's real implementations land behind the same signatures, re-run the
   demo set; tune prompts against the demo set and E's scenario failures.
7. Mermaid export, docs, prompt disclosure, model-swap proof.

## 6. Definition of done

- [ ] `make agent Q="Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars"`
      returns ≤ 3 cited recommendations, all ≤ $25, with a ≤ 40-word spoken summary.
- [ ] "…and what's the current price?" triggers `web.search` + reconciliation; the conflict is shown.
- [ ] Follow-up "which one is cheapest?" in the same session answers from memory correctly.
- [ ] An unsafe request is stopped before any tool call; an out-of-catalog request gets an honest answer.
- [ ] Switching `LLM_MODEL` between two providers needs no code change (documented run of both).
- [ ] Every run writes `logs/runs/<run_id>.json`; every LLM call is in `logs/prompts.jsonl`.
- [ ] Prompt template published on day 1; every file in `prompts/` (incl. B's and E's) follows it and is in the mapping table.
- [ ] No matching logic and no safety rules anywhere in `agent/`: grep for them, since they belong to B and E.
- [ ] `docs/architecture.md` + `docs/graph.mmd` committed.
- [ ] Graph tests run offline (`TOOLS_MOCK=1`, fake LLM via `langchain_core.language_models.fake_chat_models`).

## 7. Pitfalls

- Keep evidence and instructions separate in prompts. Tool results go in clearly delimited blocks and
  are labelled untrusted; web snippets can contain prompt injections.
- Don't let the LLM write prices from memory: the critic's numeric check catches it, but the prompt should prevent it.
- `with_structured_output` failures on small models are common, so validate and retry once, then fail gracefully.
- Streamlit reruns the script on every interaction. Don't build the graph per call; cache the compiled graph at module level.
