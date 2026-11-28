# Prompt disclosure (owner: C)

Every prompt the agent sends to an LLM lives in this folder and is loaded at runtime by
`voice_commerce.llm.prompts.load_prompt(name)`. Each run records `name.md@hash` in
`AgentResult.prompts_used` and `logs/prompts.jsonl`, so the disclosed prompts are exactly the
ones that ran. Graded deliverable: "Prompt Disclosure: 5 pts".

**One author, one template.** All prompt files here are written by C, in the template below
(defined by C on day 1). The only LLM-facing text written by someone else is the MCP **tool
descriptions**. They belong to B's server and reach the LLM through MCP discovery (`tools/list`), so
they are disclosed through B's `docs/mcp_server.md`, which dumps the discovered tools, and linked from
the table below.

> TEMPLATE: TODO(C), day 1. Replace this block with the final header + section layout.

## Mapping: file → LangGraph node / tool

| File | LangGraph node / component | Purpose |
|---|---|---|
| `system.md` | shared preamble, prepended to every node prompt | Persona, scope (kids' toys & baby catalog), citation rules, honesty rules (no invented ratings/prices) |
| `router.md` | `router` node | Intent classification, constraint extraction, ambiguity detection, safety flag |
| `planner.md` | `planner` node | Tool selection (rag.search / web.search / both), tool arguments, comparison criteria |
| `tool_use.md` | `planner` + `retriever` | Tool-call instructions: when to call which tool, argument conventions, how to treat tool results |
| `answerer.md` | `answerer` node | Top-3 grounded recommendation, inline citations, conflict notes, `spoken_summary` ≤ 40 words |
| `critic.md` | `critic` node | Grounding / citation / constraint verification |
| `guard_input.md` | `input_guard` node (when `GUARDRAIL_PROVIDER=llm`) | Input safety classification |
| `guard_output.md` | `output_guard` node (when `GUARDRAIL_PROVIDER=llm`) | Unsupported safety/health/eco claims and unsafe-advice check |
| `few_shots/` | router / planner / answerer | Few-shot examples, if used |
| *(MCP tool descriptions)* | `rag.search`, `web.search` via `tools/list` | Written by B in the server; see `docs/mcp_server.md` § Tool discovery |

Rule: no prompt strings hard-coded in Python. If a node needs a prompt, it goes here and in this table.
