# Architecture

> Owner: **C** (Leo37257). Redesign drafted by D (T0MYYY) on branch `d/agent-redesign`, pending C's review.
> The agent is `agent.runner.run_agent(text, session_id) -> AgentResult`; everything below is internal to it.

## Overview (Voice → ASR → Intent → Planning → RAG/MCP → Grounded Answer → TTS)

```mermaid
flowchart LR
    V[Voice in] --> ASR[ASR · D] --> AG
    subgraph AG["run_agent · C (LangGraph)"]
        direction LR
        G1[input guard: rules + ProofAgent + PII judge] --> R[router] --> P[planner] --> RT[retriever: tool loop + reconcile + needs judge] --> A[answer / critic: LLM writes, code verifies] --> G2[output guard: rules + ProofAgent]
    end
    RT <-- "MCP: rag.search · web.search" --> MCP[MCP server · B]
    MCP --> RAG[(catalog index · A)]
    MCP --> WEB[(live web search)]
    G1 & RT & G2 <-- "MCP" --> PA[ProofAgent Nano]
    AG --> TTS[spoken_summary → TTS · D] --> O[Voice out]
    AG --> UI[AgentResult → UI + evaluation]
```

## Design principles

1. **Structured hand-offs, no parsing of model text.** Every role passes a pydantic model (`schemas.py` §3b). Code
   never extracts meaning from an LLM's free text; it compares structured fields.
2. **One writer per piece of information.** The router writes the needs (ids `n1…`, named products `p1…`); later
   roles refer to them by id and never restate them.
3. **Every code check on a model's output is stated in that model's prompt**; anything code drops is recorded in the
   trace.
4. **Whoever judges sees only the request and the evidence**, never how an answer was produced; the one who
   judges whether a product meets a need (the needs judge) is never the one who writes the answer.
4b. **Only reliable checks may change the output** (remove a product, replace text): code on structured fields and
   ProofAgent. An LLM critic with a veto on the text was measured and removed (see "Known limitations").
5. **PII never leaves the input guard**; only masked text reaches the router, later nodes, logs and memory.
6. **Deterministic where both sides are structured** (price, rating, SKU, age, brand, material, category), **LLM
   where one side is free text** (listing titles, reviews, "other" needs, names vs products).
7. **Every LLM role has a safe degradation** (table below) or ends the turn with "please try again".
8. **Fixed schemas.** A schema built per turn (enums of this turn's ids) made Anthropic compile a new grammar on every
   call: router 7.7–8.9 s vs 2.9–3.0 s with the fixed schema. Ids are validated in code instead.

## Graph

```
START -> input_guard --(blocked | guard unavailable)--> finalize
              \-> router --(chitchat | out of scope | apology)--> finalize
                        --(clarify | block, router-written)--> output_guard -> finalize
                        \-> planner -> retriever -> answerer -> output_guard -> finalize -> END

Four agents, as the assignment lists them (Intent -> Plan -> Retrieve/Tools -> Answer/Critic): router, planner,
retriever, answerer. The router also writes its own short reply for chitchat, "how do you work?" and out-of-scope
requests (checked by ProofAgent; a fixed sentence when it writes none).
```

Export: `python -m voice_commerce.agent.graph --mermaid > docs/graph.mmd`.

## Roles and hand-offs

| Node | Does | Reads | Writes |
|---|---|---|---|
| `input_guard` | Deterministic rules (injection, secrets, self-harm, child emergency, chemical mixing, weapons); ProofAgent `check_user_message`; masks PII by position (contact data always; names / addresses unless the PII judge calls them a product, brand or character); PII regex as a backup | the transcript | `masked`, safety decisions |
| `router` | What the user wants (`RouterOutput`): task, relation to the previous turn, referenced / named products, the complete needs list (the product only), `context` (who it is for and the occasion; never a filter), `wants_other_products`, `asks_for`, clarifying question, a short reply for early exits, safety verdict with a reason. Code checks each `quote` is the user's words | masked text, last 5 turns, last 10 shown products | `router` |
| `planner` | Where to look, what to find, how to compare (`Strategy`). Web only when the user asked for current price or stock. Sets the tool budget | `router`, referenced products | `strategy`, `budget` |
| `retriever` | Task list → bounded tool-calling loop over the MCP tools (each call names its task; must needs are written into the filters by code; shown products left out when `wants_other_products`); web results through ProofAgent; relevance floor with one rewrite; reconciliation (SKU in code, then an LLM listing judge); needs judge (code for structured must needs, one LLM call for the rest and for hazards); products failing a must need never reach the answerer | `strategy`, `router`, memory | `evidence`, `tool_calls` |
| `answerer` (Answer / Critic) | The LLM picks from the evidence and writes the lead, spoken summary and optional follow-up (`AnswerOutput`), also when nothing was found. Code verifies: picks in the evidence, must needs with the price the card shows, "which is cheapest / best rated" over every product asked about; a removed or replaced pick replaces the text with a plain sentence naming the top card. Cards, citations, `answer_text` lines and caveats are built in code | `router`, `strategy.criteria`, `evidence` | `answer`, `recommendations`, `critic` (the checks, for E) |
| `output_guard` | Secret-echo rule + ProofAgent `check_reply` on LLM-written text | answer / router reply | safety decisions, replaced text on a block |
| `finalize` | `AgentResult`, display, legacy fields, memory | everything | `result`, `history`, `shown_products` |

### Retriever loop

Tasks: candidates, one per named product, one price check per product (referenced products, or the ones found this
turn, at most 3). Budget per turn: rag = named + candidates + 1 relaxed retry; web = products to check; capped by
`TOOL_BUDGET_CAP` (8). The loop stops when every task is settled, the budget is spent, the LLM sends no calls, a round
changes nothing, after 3 rounds, or after 20 s. A failed LLM call → one catalog search built in code.

### Must-satisfy needs

| Need | Checked by | Removed when |
|---|---|---|
| price, age, rating, brand, material | code, against the product's fields | not met, or the field is missing |
| product type | code: every word in the category or title; otherwise the needs judge | not shown and not met |
| other ("no batteries") | the needs judge (retriever, one LLM call) | not met or unknown |

A brand or a material falls back to the user's word when the router left the value empty ("wooden" ~ "wood"). A need
without a number (an age the router could not read) is not a filter. "Which one is cheapest / best
rated?" about shown products is decided in code over every referenced product; a wrong top pick is replaced by the
right card with a neutral sentence.

All picks removed → "none fit" and the requirement that could not be confirmed is named. For questions about
products already shown (e.g. their current price) the products stay and unmet needs become caveats.

### Degradation when an LLM call fails

| Role | Degradation |
|---|---|
| PII judge | mask every name and place |
| router | "please try again" |
| planner | default strategy from the router's output |
| retriever | one catalog search built in code; no price checks |
| reconciliation | SKU matches only |
| needs judge | the needs only it can judge count as unknown (products removed); no hazard notes |
| answerer | evidence products in order with a plain sentence naming the top card; nothing found: a fixed sentence |
| ProofAgent | "the safety check isn't available, please try again" |

## Memory

`history`: last 5 turns `{user (masked), assistant (spoken)}`. `shown_products`: last 10 products shown, full data,
with the turn and rank. Both are fixed-length queues (`state.keep_last`), kept by the checkpointer per `session_id`.

## AgentResult

Unchanged fields keep their meaning (`display`, `answer_lead`, `answer_text`, `spoken_summary`, `recommendations`,
`citations`, `caveats`, `follow_up`, `tool_calls`, `safety`, `trace`). `intent`, `plan`, `critic` and
`reconciliations` are filled by mapping for existing consumers (E's evaluation). New optional fields: `router`,
`strategy`, `evidence` (`critic_output` stays in the schema, unused). `critic` holds the answerer's code checks.

## Model-agnostic LLM configuration

All model use goes through `llm/provider.py`; the provider is one `.env` line (`LLM_MODEL`, `LLM_MODEL_FAST`).
`structured(schema, …)` uses `json_schema` structured output for `anthropic:*`. The retriever keeps **function
calling** on: the MCP tools are discovered with `tools/list` and bound with aliased names (`rag_search`,
`web_search`), plus the two arguments code strips (`task_id`, `relaxed_needs`).

## Logging

| File | Written by | Content |
|---|---|---|
| `logs/runs/<run_id>.json` | `finalize` | the whole `AgentResult` (masked text only) |
| `logs/prompts.jsonl` | `llm/provider.py` | one line per LLM call: node, `prompt_id` (`name.md@hash`), model, latency |
| `logs/guardrails.jsonl` | `guardrails/audit.py` | one line per `SafetyDecision` |
| `logs/mcp_tool_calls.jsonl` | B's server | request / response per MCP call |

## Known limitations

- The assignment's role split is heavier than this task needs (planner and retriever separate; comparison criteria
  could come from the router), which costs LLM calls and latency.
- No LLM checks the prose at runtime: a sentence can contradict the cards ("7–12 years is a bit young for a
  10-year-old"). Measured on Haiku, an LLM critic flagged 13 supported sentences for 1 real problem and replaced 7 of
  11 product answers with a fixed sentence (docs/agent_redesign/why.html); a judge belongs in the offline evaluation.
- When the evidence itself is insufficient, the agent does not re-plan; one search per turn (several recipients: the
  router asks which first).
- The needs judge and the answerer are the same model family (only a Haiku key is available); independence comes only
  from what each one sees.
- Live prices are checked only when the user asks for them.
- The PII judge sends the message to the LLM provider (like ProofAgent, inside the guardrail layer).
