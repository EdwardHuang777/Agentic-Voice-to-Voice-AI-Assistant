# Prompt disclosure

Every prompt the system sends to an LLM lives in this folder and is loaded at runtime by
`voice_commerce.llm.prompts.load_prompt(name)`. Each run records `name.md@hash` in
`AgentResult.prompts_used` and `logs/prompts.jsonl`, so the disclosed prompts are exactly the
ones that ran. Graded deliverable: "Prompt Disclosure: 5 pts", which **C is accountable for**.

## One format for three authors

C writes most prompts, B writes `tool_instructions.md`, and E writes `guard_*.md`. All files follow
**one template, which C defines here as their first task** (handoff_C.md §4.0). Each file starts with
a header naming the node or tool it belongs to. B and E use the template as written; ask C before changing it.

> TEMPLATE: TODO(C), first hour. Replace this block with the final header + section layout.

## Mapping: file → LangGraph node / tool

| File | LangGraph node / component | Author | Purpose |
|---|---|---|---|
| `system.md` | shared preamble, prepended to every node prompt | C | Persona, scope (kids' toys & baby catalog), citation rules, honesty rules (no invented ratings/prices) |
| `router.md` | `router` node | C | Intent classification, constraint extraction, ambiguity detection, safety flag (category list from E's `guardrails/policies.py`) |
| `planner.md` | `planner` node | C | Tool selection (rag.search / web.search / both), tool arguments, comparison criteria |
| `tool_instructions.md` | tool descriptions given to the LLM in `planner` | B | How and when to call each MCP tool, argument conventions |
| `answerer.md` | `answerer` node | C | Top-3 grounded recommendation, inline citations, conflict notes, `spoken_summary` ≤ 40 words |
| `critic.md` | `critic` node | C | Grounding / citation / constraint verification |
| `guard_input.md` | `input_guard` node → `guardrails.check_input` (when `GUARDRAIL_PROVIDER=llm`) | E | Input safety classification |
| `guard_output.md` | `output_guard` node → `guardrails.check_output` (when `GUARDRAIL_PROVIDER=llm`) | E | Unsupported-claim and unsafe-advice check |
| `few_shots/` | router / planner / answerer | C | Few-shot examples, if used |

Rule: no prompt strings hard-coded in Python. If a node needs a prompt, it goes here and in this table.
