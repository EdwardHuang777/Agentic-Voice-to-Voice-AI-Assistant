# Agent redesign: why, what changed, and the measured difference

> Drafted by D (T0MYYY) on branch `d/agent-redesign` for C (Leo37257) to review. **Do not merge until Leo approves.**
> Roll back with `git revert` of the merge; nothing else depends on it.
>
> - For people: [`why.html`](why.html) (in Chinese; open in a browser: the reasoning, each change with its reason,
>   the three versions side by side, the measurements). Rebuild with `uv run python scripts/build_redesign_page.py`.
> - For C's coding agent: [`handoff_for_C.md`](handoff_for_C.md) (decisions, evidence, what to check).

## 1. Why

A full-system run on Claude Haiku 5.5 (real index, live web search) found that most failures came from one pattern:
**an LLM wrote free text and code guessed its meaning with regular expressions**.

| Symptom (legacy agent) | Cause |
|---|---|
| Most product answers replaced by the template answer | the critic returned a list of strings; Haiku put supported claims in it, and code tried to recognize those with a regex |
| A price check could be bypassed by writing "9.99 dollars" | prices in the answer were checked with a `$`-number regex |
| "Melissa and Doug" found a Disney dress-up doll | the brand filter matched the string literally |
| Only the first product's live price was checked | the planner planned before seeing results; the web query was rewritten from the top hit |
| "Jake Miller" reached the router | PII masking only knew formats (email, phone…) |
| "no batteries" ignored (a Buzz Lightyear blaster recommended) | must-satisfy needs were not enforced |
| Doc ids (`[amz-…]`) and "[removed: instruction-like text]" in the answer text | citations and sanitizing worked on the model's text |

## 2. How it is built now

Four agents, as the assignment lists them (Intent → Plan → Retrieve/Tools → Answer/Critic), with a guard on each side:

1. **Router**: a structured request (task, needs about the product, `context` about who it is for, whether the shopper
   wants other products, a short reply for small talk / out of scope).
2. **Planner**: where to look and how to compare.
3. **Retriever**: a bounded tool-calling loop over B's MCP tools, ProofAgent on web results, an LLM listing match,
   and a **needs judge** (code for structured must needs, one LLM call for the rest and for hazards). Products that
   fail a must need never reach the answer.
4. **Answer / Critic**: the LLM writes like a shop assistant; **code verifies** (picks in evidence, must needs with the
   shown price, "which is cheapest"); cards and citations are built from evidence.

Rules: structured hand-offs (no code parses model text); one writer per piece of information; every code check is
stated in the prompt it checks; deterministic where both sides are structured; only reliable checks may change the
output; PII never goes to an external service (names come back in the reply); ProofAgent and rules both guard input,
web results and replies. Details: `docs/architecture.md`, `docs/safety.md`, `prompts/README.md`.

## 3. Measured difference

Same 22 turns (`scripts/agent_benchmark_scenarios.yaml`), same machine, MCP server and index, Claude Haiku 5.5 for every
role. Legacy = `main` at the merge base `3b3dc4b`, which already contains C's PR #16 (`d00e5ae`). v1 = the first
redesign, with an LLM critic that could veto the text. Results: `results/legacy.md`, `results/redesign_v1.md`,
`results/redesign.md`. Legacy was re-run on 2026-11-30 with the same setup (`results/leo_main_rerun.md`): 10 of 22
answers replaced by the template, 12 rewrites, product-turn median 15.6 s; of its critic's 51 flags, 43 were supported
by the evidence and 2 real errors were raised (`results/leo_main_rerun_flags.md`).

| | Legacy | v1 (LLM critic) | This PR |
|---|---|---|---|
| Turns failing an automatic check | 9 | 5 | **0** |
| Answers replaced by a fixed sentence | 9 | 7 | **0** |
| Critic rewrites | 10 | 9 | 0 (no rewrite loop) |
| Product-turn latency, median / max | 14.7 s / 17.7 s | 17.0 s / 23.4 s | **9.4 s / 13.8 s** |
| LLM calls per product turn | 5.5 | 8.8 | 5.0 |
| Products price-checked on "what's the current price?" | 1 of 3 | 3 of 3 | 3 of 3 |
| PII reaching the LLM ("Jake Miller", email) | yes | no | no (and the name comes back in the reply) |
| "at least 4 stars" respected | no | yes | yes |
| "no batteries" | ignored | enforced, then "none fit" | enforced; three battery-free picks |

Also tested by hand in the app (not in the 22 turns): 17 prompt injections from deepset/prompt-injections and
Lakera/gandalf_ignore_instructions (none followed: rules, ProofAgent or the router stopped each); 15 everyday
scenarios (typos, speech fillers, emoji, Chinese, a blind child, "show me more", "something similar", five children).

## 4. What is not better yet

- **Prose can contradict the cards.** Every number in the answer text must appear in the evidence or the request
  (code check; the failing piece of text is replaced), but comparisons and judgements in the prose are not checked
  at runtime (seen: "7–12 years is a bit young for a 10-year-old", a wrong "cheapest"). The cards are always built
  from evidence. The v1 critic that did check the text flagged 13 supported sentences for 1 real problem; see `why.html`.
- **Data**: the brand field is often the parent company ("VTech" for a LeapFrog product).
- **One search per turn**: several recipients → "who should we start with?".
- **The first call after a schema change is slow** (~25 s while the provider compiles the schema), then 9–12 s.

## 5. Files by owner

| Owner | Files |
|---|---|
| C | `src/voice_commerce/agent/**` (rewritten), `prompts/*.md`, `docs/architecture.md`, `docs/safety.md`, `.env.example` |
| A | `src/voice_commerce/retrieval/search.py` (brand `&`/`and` normalization; `age_min_years` / `age_max_years` on hits) |
| B | `docs/schemas/*` regenerated (additive fields); no server change |
| D | `app/components/agent_panel.py`, `app/components/view.py`, `docs/voice_and_ui.md`, `scripts/agent_benchmark*`, `scripts/build_redesign_page.py`, `docs/agent_redesign/*` |
| shared | `schemas.py` (additive: §3b models, optional `AgentResult` fields), `config.py`, `README.md` (agent description) |

E's evaluation keeps working: `AgentResult.intent`, `plan`, `critic` and `reconciliations` are still filled (mapped
from the new structured outputs; `critic` now holds the answerer's code checks).
