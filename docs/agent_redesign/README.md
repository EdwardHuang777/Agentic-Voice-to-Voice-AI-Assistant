# Agent redesign: why, what changed, and the measured difference

> Drafted by D (T0MYYY) on branch `d/agent-redesign` for C (Leo37257) to review. **Do not merge until Leo approves.**
> Roll back with `git revert` of the merge; nothing else depends on it.

## 1. Why

A full-system audit with Claude Haiku 5.5 (real index, live Serper) found that most failures came from one
pattern: **an LLM wrote free text and code guessed its meaning with regular expressions**.

| Symptom (legacy agent) | Cause |
|---|---|
| Most product answers replaced by the template answer | the critic returned a list of strings; Haiku put supported claims in it ("… so this is supported"), and code tried to recognize those notes with a regex |
| A price check could be bypassed by writing "9.99 dollars" | prices in the answer were checked with a `$`-number regex |
| "Melissa and Doug" found a Disney dress-up doll | the brand filter matched the string literally |
| Only the first product's live price was checked; the caveat said "no current listing" for products never searched | the planner planned before seeing results; the retriever rewrote one web query from the top hit |
| "Jake Miller" reached the router | PII masking only knew formats (email, phone…) |
| A sentence starting with "and" or containing "them" became a follow-up; "online" forced a live search | a regex intent parser was merged over the LLM's intent |
| "Why can't you help me?" after a refusal was not handled | refusals were a fixed sentence without a reason |

## 2. Principles of the redesign

1. Structured hand-offs between roles; **no code parses LLM free text**.
2. One writer per piece of information; other roles refer to it by id.
3. Every check code applies to an LLM's output is stated in that LLM's prompt; dropped items are traced.
4. The critic sees only the request, the evidence and the answer, never the reasoning behind it.
5. PII never leaves the input guard.
6. Deterministic where both sides are structured (price, rating, SKU, age, brand, material, category); LLM where one
   side is free text.
7. Every LLM role degrades safely or says "please try again".
8. ProofAgent Nano and deterministic rules both guard input, web results and replies (the course requires ProofAgent
   to be on during the demo).

Details: `docs/architecture.md`, `docs/safety.md`, prompts in `prompts/` (map in `prompts/README.md`).

## 3. Measured difference

Same 22 turns (`scripts/agent_benchmark_scenarios.yaml`), same machine, same MCP server and index, Claude Haiku 5.5 for
every role. Legacy = `main` at the merge base, run from a worktree. Results: `results/legacy.md`, `results/redesign.md`.

| | Legacy | Redesign |
|---|---|---|
| Turns failing an automatic check | 9 | 5 (all five: "no fallback text") |
| Template / fallback answers | 9 | 7 |
| Critic revisions | 10 | 9 |
| Products price-checked on "what's the current price?" | 1 of 3 | 3 of 3 |
| PII reaching the router ("Jake Miller", email) | yes | no (masked; "Melissa and Doug" kept) |
| "at least 4 stars" respected | no (an unrated product shown) | yes |
| "Which one is cheapest?" | one product | one product (checked in code over every shown product) |
| "Why can't you help me?" after a refusal | answered as "not in our catalog" | safe reply (ProofAgent blocked the router's explanation) |
| Comparison keeps both named products | yes | yes |
| Must-satisfy needs ("no batteries") | ignored (a Buzz Lightyear toy recommended) | enforced: "I couldn't confirm that any … meets: with no batteries" |
| Product-turn latency, median / max | 14.7 s / 17.7 s | 17.0 s / 23.5 s |
| LLM calls per product turn | 5.5 | 8.8 |
| Failed LLM calls | 0 | 0 |

The redesign run is after the whole-branch review fixes (`results/redesign.md`, 2026-11-29).

## 4. What is not better yet

- **The critic still ends 7 of 11 product turns with the neutral fallback sentence.** The cards are right; the text
  is "Here are 3 options … The details are on the cards." The problems that survive both independent checks are
  almost all false: "suited to a three-year-old" for an age range of 3–8 years, a review quoted as a review,
  "both are under $15" when they are. Most are of type `unsupported`.
- **Latency is worse** (+2.3 s median): more roles call an LLM (PII judge, retriever, reconciliation), the critic
  makes two calls (in parallel), and most product turns pay for one revision. Per-turn schemas made it far worse
  (+5–6 s per call) until every schema was made fixed.
- **Strictness has a cost**: a must-satisfy need the evidence cannot confirm ("no batteries") now yields "none fit"
  instead of an unverified recommendation.
- **ProofAgent's `NEEDS_REVIEW` counts as a block** (2 of 36 replies in one run, e.g. "Risks: Deception. flagged:
  date"): those answers keep their cards with neutral text.

## 5. Files by owner

| Owner | Files |
|---|---|
| C | `src/voice_commerce/agent/**` (rewritten), `prompts/*.md`, `docs/architecture.md`, `docs/safety.md`, `.env.example` |
| A | `src/voice_commerce/retrieval/search.py` (brand `&`/`and` normalization; `age_min_years` / `age_max_years` on hits) |
| B | `docs/schemas/*` regenerated (ProductHit gained two optional fields); no server change |
| D | `app/components/view.py`, `app/components/agent_panel.py`, `docs/voice_and_ui.md`, `scripts/agent_benchmark*` |
| shared | `schemas.py` (additive: new models in §3b, optional `AgentResult` fields, `"llm"` match method), `config.py` |

E's evaluation keeps working: `AgentResult.intent`, `plan`, `critic` and `reconciliations` are still filled (mapped
from the new structured outputs).
