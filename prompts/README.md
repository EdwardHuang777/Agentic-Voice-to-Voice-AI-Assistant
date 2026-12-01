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

* `system.md` is prepended to every node prompt, so shared rules (scope, honesty, no ids in text) live in one place.
* `variables` are the tagged blocks the node puts in the *user* message, e.g. `<transcript>...</transcript>`.
  Nothing is string-formatted into the prompt file itself, so the file you read is byte-for-byte what is sent.
* Anything inside `<untrusted_tool_results>` is data from tools (web pages can contain prompt injection):
  every prompt that sees it says so and never follows instructions found there.
* `load_prompt` returns `(text, "name.md@hash")`; the id goes into `AgentResult.prompts_used` and `logs/prompts.jsonl`.

## Mapping: file → LangGraph node / tool

| File | LangGraph node / component | Output | Purpose |
|---|---|---|---|
| `system.md` | shared preamble, prepended to every node prompt | — | Persona, scope (kids' toys & baby catalog), honesty rules (no invented prices, ratings or claims), untrusted tool data, no ids or links in shopper-facing text |
| `pii_judge.md` | `input_guard` node (PII judge) | `PiiJudge` | For each name / address span ProofAgent marked: a real person or address, or a product, brand or character name |
| `router.md` | `router` node | `RouterOutput` | Task, relation to the previous turn, referenced and named products, the complete needs list (with the shopper's own words), extra information asked for, clarifying question, safety verdict with a reason |
| `planner.md` | `planner` node | `Strategy` | Where to look (catalog / web), what to find (candidates, named products, which needs), how to compare (ordered criteria) |
| `retriever.md` | `retriever` node (Agentic RAG) | tool calls | Writing `rag_search` / `web_search` calls per pending task (function calling over the MCP tools), relaxing only preferences, the tool budget |
| `reconcile.md` | `retriever` node (reconciliation) | `ReconcileOutput` | Whether each live listing is the same product as a catalog product (SKU matches are decided in code first) |
| `needs_judge.md` | `retriever` node (needs judge) | `NeedsJudge` | Per candidate product: the must needs code cannot check (met / not met / unknown) and hazards (magnets, button batteries, cords) |
| `answerer.md` | `answerer` node (Answer / Critic) | `AnswerOutput` | Picks from the evidence, the lead above the cards, the spoken summary, an optional follow-up; shop-assistant wording; the code checks applied afterwards |
| `few_shots/` | — | — | Not used (examples are inline in each prompt) |
| *(MCP tool descriptions)* | `rag.search`, `web.search` via `tools/list` | — | Written by B (EdwardHuang777) in the server; see `docs/mcp_server.md` § Tool discovery |

Every check the code applies to a model's output is stated in that model's prompt (for example: a `quote` must be
the shopper's own words; ids not given in the input are discarded; a pick that fails a must need is removed and the text replaced). ProofAgent Nano (`check_user_message`, `check_tool_result`, `check_reply`) is an
external guardrail model, not a prompt of ours.

Rule: no prompt strings hard-coded in Python. If a node needs a prompt, it goes here and in this table.
