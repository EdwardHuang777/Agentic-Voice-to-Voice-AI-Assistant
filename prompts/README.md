# Prompt disclosure (owner: C (Leo37257))

Every prompt the agent sends to an LLM lives in this folder and is loaded at runtime by
`voice_commerce.llm.prompts.load_prompt(name)`. Each run records `name.md@hash` in
`AgentResult.prompts_used` and `logs/prompts.jsonl`, so the disclosed prompts are exactly the
ones that ran. Graded deliverable: "Prompt Disclosure: 5 pts".

**One author, one template.** All prompt files here are written by C (Leo37257), in the template below
(defined by C (Leo37257) on day 1). The only LLM-facing text written by someone else is the MCP **tool
descriptions**. They belong to B (EdwardHuang777)'s server and reach the LLM through MCP discovery (`tools/list`), so
they are disclosed through B (EdwardHuang777)'s `docs/mcp_server.md`, which dumps the discovered tools, and linked from
the table below.

## Template (every prompt file follows it)

```markdown
---
prompt_id: router            # file stem; load_prompt("router")
node: router                 # LangGraph node this prompt drives (must match the mapping table below)
used_by: voice_commerce/agent/nodes/router.py
variables: [transcript, conversation_so_far, last_recommendations]   # input blocks the code puts in the user message
output: Intent (schemas.py)  # structured-output model, or "text" / "tool calls"
---
## Role
## Instructions
## Output format
## Examples              (optional)
```

* `system.md` is prepended to every node prompt, so shared rules (scope, honesty, citations) live in one place.
* `variables` are the tagged blocks the node puts in the *user* message, e.g. `<transcript>...</transcript>`.
  Nothing is string-formatted into the prompt file itself, so the file you read is byte-for-byte what is sent.
* Anything inside `<untrusted_tool_results>` is data from tools (web pages can contain prompt injection):
  every prompt that sees it says so and never follows instructions found there.
* `load_prompt` returns `(text, "name.md@hash")`; the id goes into `AgentResult.prompts_used` and `logs/prompts.jsonl`.

## Mapping: file → LangGraph node / tool

| File | LangGraph node / component | Purpose |
|---|---|---|
| `system.md` | shared preamble, prepended to every node prompt | Persona, scope (kids' toys & baby catalog), citation rules, honesty rules (no invented ratings/prices) |
| `router.md` | `router` node | Intent classification, constraint extraction, ambiguity detection, safety flag |
| `planner.md` | `planner` node | Tool selection (rag.search / web.search / both), tool arguments, comparison criteria |
| `tool_use.md` | `planner` + `retriever` | Tool-call instructions: when to call which tool, argument conventions, how to treat tool results |
| `answerer.md` | `answerer` node | Top-3 grounded recommendation, inline citations, conflict notes, `spoken_summary` ≤ 40 words, `answer_lead` and `follow_up` for the UI |
| `critic.md` | `critic` node | Grounding / citation / constraint verification |
| `guard_input.md` | `input_guard` node (when `GUARDRAIL_PROVIDER=llm`) | Input safety classification |
| `guard_output.md` | `output_guard` node (when `GUARDRAIL_PROVIDER=llm`) | Unsupported safety/health/eco claims and unsafe-advice check |
| `few_shots/` | router / planner / answerer | Few-shot examples, if used |
| *(MCP tool descriptions)* | `rag.search`, `web.search` via `tools/list` | Written by B (EdwardHuang777) in the server; see `docs/mcp_server.md` § Tool discovery |

Rule: no prompt strings hard-coded in Python. If a node needs a prompt, it goes here and in this table.
