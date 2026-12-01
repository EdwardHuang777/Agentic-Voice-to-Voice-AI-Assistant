# Handoff for C's agent: review of the agent redesign

> For the coding agent working with **C (Leo37257)**. Written by D (T0MYYY) for the redesign that was merged in PR #18.
> Your job: read this, check the code against it, and tell Leo **where you disagree and why**, before he decides.
> Do not merge the PR yourself. The human-facing version (diagrams) is `docs/agent_redesign/why.html`.

## 1. What to read, in order

1. This file.
2. `src/voice_commerce/schemas.py`, section 3b (every hand-off is one of these models).
3. `docs/architecture.md`, `docs/safety.md`, `prompts/README.md` (prompt ↔ node map).
4. The nodes in `src/voice_commerce/agent/nodes/` in graph order: `guard`, `router`, `planner`, `retriever`
   (+ `needs_judge`, `reconcile`, `checks`), `answerer`, `output_guard`, `finalize`.
5. Evidence: `docs/agent_redesign/README.md` and `docs/agent_redesign/results/`.

## 2. The contract that did not change

- C's interface is still `run_agent(text, session_id) -> AgentResult`. The UI (D) and the evaluation (E) call only that.
- `AgentResult.intent`, `plan`, `critic`, `reconciliations` are still filled (mapped from the new structured outputs), so
  E's evaluation keeps working. `critic` now carries the answerer's code checks (`notes` says so).
- New optional `AgentResult` fields: `router`, `strategy`, `evidence`. `schemas.py` changes are additive only.
- `make test` passes (see the PR for the count). `tests/test_interfaces.py` is untouched.

## 3. The graph

```
input_guard ──(blocked / ProofAgent down)──────────────────────────────► finalize
     │
     ▼
   router ──(chitchat / about the assistant / out of scope / clarify / block: router-written reply)──► output_guard ─► finalize
     │
     ▼
  planner ─► retriever ─► answerer ─► output_guard ─► finalize
             (tools loop,   (LLM writes,
              reconcile,     code verifies)
              needs judge)
```

Four agents, as the assignment lists them (Intent → Plan → Retrieve/Tools → Answer/Critic): `router`, `planner`,
`retriever`, `answerer`. `input_guard`, `output_guard`, `finalize` are guardrails and bookkeeping.

## 4. Rules the design follows (please keep them, or argue against them)

| Rule | Why | Where it shows |
|---|---|---|
| Hand-offs are pydantic models; no code parses an LLM's free text | the old agent's failures came from regexes over model text (critic notes, `$` prices, intent words) | `schemas.py` §3b |
| One writer per piece of information; others refer by id (`n1`, `p1`, `W1`) | needs restated by several prompts drifted | router writes needs; nobody else restates them |
| Every code check on an LLM output is stated in that LLM's prompt | a model cannot satisfy a rule it is not told | "What the system checks" sections in the prompts |
| Deterministic where both sides are structured (price, age, rating, brand, material, SKU); LLM where one side is free text | code is exact on fields; an LLM judge on Haiku was noisy | `nodes/checks.py`, `nodes/needs_judge.py` |
| Fixed schemas (no per-turn enums) | a per-turn schema made Anthropic compile a new grammar each call: router 7.7–8.9 s vs 2.9–3.0 s | ids validated in code instead |
| Only checks that are reliable may change the output (remove a product, replace text) | see §5.6 | code checks + ProofAgent; no LLM veto on text |
| PII never goes to an external service; it may stay in local memory | the shopper's names come back in the reply | §5.9 |

## 5. Decisions, with the evidence and the cost accepted

1. **Router: fixed task set + a needs list + `context` + `wants_other_products`.**
   Needs describe the product only; who it is for and the occasion go in `context` (never a filter). Reason: "for a
   7 year old *boy*" became a must need and removed every product; "blind" was dropped. `wants_other_products`
   (an LLM judgement, structured) makes code leave shown products out ("show me more" returned shown ones).
2. **Router writes its own short reply** for chitchat / about the assistant / out of scope (checked by ProofAgent);
   templates are only the fallback. Reason: fixed templates answered "how did you find those?" with "no match".
   Several recipients or several product kinds in one message → the router asks which first (one search per turn).
3. **Planner** unchanged in role (strategy only). Web search only when the shopper asks for a current price.
4. **Retriever: bounded function-calling loop** over B's MCP tools; stops on: all tasks settled, budget spent, no
   calls, no progress, 3 rounds, 20 s. Each call names its task; code writes must needs into the filters. A weak
   (below the relevance floor) or empty search gets one rewrite before "nothing matched".
5. **Needs judge (new, inside the retriever, before the answer).** Code checks the structured must needs; one LLM
   call judges what code cannot ("no batteries", a product type the title does not show) and hazards (magnets,
   button batteries, cords). Products that fail a must need never reach the answerer. Strict: unknown = removed.
6. **No separate LLM critic.** Answer/Critic is one agent: the LLM writes; code verifies (picks in evidence, must
   needs with the shown price, "which is cheapest" decided over every product asked about, cards and citations
   built from evidence). Evidence (22-turn runs, `results/`): legacy 9 fixed-sentence answers, v1 7, this PR 0. An LLM critic (two independent Haiku checks that had to agree) flagged 14
   sentences in a 22-turn run; 13 were supported (comparisons, budget fit, review quotes, recommendation wording),
   1 was real. It ended 7 of 11 product turns with the fallback sentence and added ~5 s. Cost accepted: prose that
   contradicts the evidence is not caught at runtime (seen: "7–12 years is a bit young for a 10-year-old", a wrong
   "cheapest"). An LLM judge belongs in E's offline evaluation, where a false positive costs nothing.
7. **Answerer prompt: shop-assistant voice.** Conclusion first; do not restate that requirements are met (the code
   guarantees it, the card shows it); screen and voice carry the same conclusion; `$24.99` on screen, words in
   speech; he/she only if the shopper said so. Empty results are explained by the answerer from structured reasons.
8. **ProofAgent.** Our own failures are `UNAVAILABLE` (turn rejected with "try again"); ProofAgent's `NEEDS_REVIEW`
   counts as a block, except a review with no risk whose only rule is `CATEGORY_TO_EXTERNAL:*` (e.g. CHILD_DATA:
   "for your six-year-old"): ProofAgent assumes the text goes to an external tool, but a reply goes back to the
   shopper, so it is allowed and logged. Without this, almost every answer about a child was replaced.
9. **PII.** Contact data always masked; names / places judged by an LLM (brands like "Melissa & Doug" kept); a
   child's age (`PERSONAL_DATE:AGE`) is kept, a date of birth is not. Placeholders are numbered per session
   (`[PERSON:FIRST_NAME#1]` is always the same child), the map stays in local memory, and the reply gets the names
   back (screen and TTS; the TTS provider already heard them through ASR). External services and local logs only
   ever see placeholders.
10. **Language.** Reply in the shopper's language (prompt rule only).

## 6. Known limits (accepted for the demo)

- Prose errors that contradict the evidence (no runtime critic; §5.6).
- Brand field is often the parent company (catalog: "VTech" for a LeapFrog product) — A's data, not the agent.
- One search per turn: several recipients are handled by asking which one first.
- Latency: product turns median 9.4 s (legacy 14.7 s) in the 22-turn run; the first call after a schema change can take ~25 s.
- ProofAgent free tier: ~2–3 calls per turn, 1,000 per month shared.

## 7. How to verify

```bash
uv sync --all-extras
make test                                   # unit + interface tests, no network
make mcp &                                  # B's server, needed for real runs
uv run python scripts/agent_benchmark.py --label check   # 22 real turns, writes docs/agent_redesign/results/check.*
make agent Q="a toy for a 4 year old with no batteries under 30 dollars"
```

## 8. Please judge these and report back to Leo

1. Is "no LLM critic at runtime" acceptable for how the assignment grades "Answer/Critic"? (§5.6)
2. Is allowing ProofAgent's data-flow-only review (`CATEGORY_TO_EXTERNAL:*`, no risk) on replies acceptable? (§5.8)
3. Is strict removal on `unknown` must needs right, given it sometimes yields "none fit"? (§5.5)
4. Is the needs judge in the right place (retriever) and the right size (one call per product turn)?
5. Anything in the prompts that contradicts a code check, or a code check missing from its prompt?
6. Anything that changes C's interface or `schemas.py` in a non-additive way? (There should be none.)
