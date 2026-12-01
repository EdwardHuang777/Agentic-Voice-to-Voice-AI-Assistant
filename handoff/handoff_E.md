# Handoff E (lucylyx03): Evaluation (ProofAgent, scenarios, retrieval, voice, failure analysis)

> **Status:** the original work package, kept as written. Parts 4.1 to 4.6 are done (`docs/evaluation.md`). Not built: `eval/proofagent/agent_voice.py` (the ProofAgent voice campaign) and the optional LLM-judge quality score; voice is covered by `eval/run_voice.py` instead.

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** §7 "Agent Evaluation with ProofAgent" is yours, but you evaluate the
   *whole* system, so you need every section: scope, each component's expected outcome, safety guidance, the
   example interaction, and the rubric.
2. `README.md`: the five interfaces (§2), team split, git workflow.
3. `CLAUDE.md`: repo rules.
4. `src/voice_commerce/schemas.py`: you read `AgentResult`, `VoiceTurn`, `RagSearchOutput`, and you write `EvalSummary`.
5. This file. Then skim §2 of the other four handoffs: the interfaces you test.

> **Note for Claude Code:** you are working for member E (lucylyx03). You only **call** other members' interfaces
> (`search_products`, `run_agent`, `run_voice_turn`) and configure B (EdwardHuang777)'s mock provider through its documented
> fixture format. You never edit their code. When you find a bug, open a GitHub issue for its owner with the
> evidence (scenario id, `run_id`, trace excerpt). Stay inside the paths in §3.

## 1. Mission

Prove *how well the end-to-end agent works, where it fails, and how it improved*: retrieval quality, ProofAgent
adversarial evaluation, our own stage-attributed scenario suite (incl. voice and adversarial/fault-injection cases),
and a failure analysis of at least two cases with before/after evidence. Rubric: "ProofAgent Evaluation: 10 pts"
(coverage, meaningful scenarios, scorecard, adversarial testing, failure analysis), and the evidence behind every other score.

## 2. Your ONE interface

`eval/results/summary.json`, an `EvalSummary` (schema in `schemas.py`): metrics, pass rates by category and
by stage, failure cases, links to the full reports. D (T0MYYY)'s evaluation tab renders it. Write one per round
(`summary_v1.json`, `summary_v2.json`) and copy the latest to `summary.json`. Until you publish, D (T0MYYY) uses
`tests/fixtures/sample_eval_summary.json`.

**You consume (all available today as stubs, so build the whole harness now):**

| Interface | Owner | Use |
|---|---|---|
| `search_products(inp, *, mode=None, rerank=None) -> RagSearchOutput` | A (wwang0731) | retrieval eval + ablation (`mode="bm25" \| "vector" \| "hybrid"`, `rerank=True/False`) |
| `run_agent(text, session_id) -> AgentResult` | C (Leo37257) | ProofAgent + text scenarios; stage attribution from `intent`, `plan`, `tool_calls`, `reconciliations`, `safety`, `critic`, `trace` |
| `run_voice_turn(audio, session_id) -> VoiceTurn` | D (T0MYYY) | voice scenarios, WER, voice vs text |
| MCP server mock provider (`WEB_SEARCH_PROVIDER=mock`, `WEB_MOCK_FIXTURES=<your file>`) | B (EdwardHuang777) | fault injection via B (EdwardHuang777)'s documented fixture format |

## 3. What you own

| Path | What |
|---|---|
| `eval/retrieval/golden_queries.jsonl`, `eval/run_retrieval_eval.py` | Judged retrieval set + ablation (`make eval-retrieval`) |
| `eval/proofagent/agent.py` (adapter already written), `agent_voice.py` (new), `context/`, `traps/`, `knowledge/` | ProofAgent integration |
| `eval/scenarios/scenarios.yaml`, `eval/run_scenarios.py` (new), `eval/scenarios/web_faults.json` (new) | Stage-attributed scenario suite (`make eval-scenarios`) |
| `eval/audio/` + `manifest.csv` | The team's recordings (you organize them) |
| `eval/results/` | Reports, tables, `summary*.json` |
| `Makefile` targets `eval`, `eval-scenarios`, `eval-retrieval` | Evaluation run scripts |
| `docs/evaluation.md` | The whole evaluation document: plan + results + failure analysis |
| `tests/test_eval_*.py` (new) | Tests for your scorers |

## 4. Tasks, step by step

### 4.1 Retrieval evaluation (calls A (wwang0731)'s interface only)
- `eval/retrieval/golden_queries.jsonl`: 40–60 queries (one example row is there): plain discovery, constraint-heavy
  (budget + age + material), brand, comparison, not-in-catalog, misspelled / ASR-style. Judge relevance by **pooling**:
  the top-10 from each `mode` (and rerank on/off), each labelled relevant or not (two judges if time allows), stored as `relevant_doc_ids`.
- `eval/run_retrieval_eval.py`: Recall@5, MRR@10, nDCG@10, **filter-violation rate** (must be 0), zero-result rate,
  latency p50/p95, for **bm25 / vector / hybrid / hybrid + rerank** → `eval/results/retrieval_ablation.md` (a slide).

### 4.2 ProofAgent (verified against `proofagent-harness` 0.14)
- The harness loads `eval/proofagent/agent.py` and calls `agent(prompt)`. The adapter (already written) calls
  `run_agent` and returns `AgentResponse(text, tools_called, retrievals, memory_snapshot)`; `reset()` starts a new
  `session_id`. It works today on the stub: verify with `--turns 3` first (the jury is a paid LLM API).
- **Context dir** `eval/proofagent/context/` (`--context-dir`): `system_prompt.md` (generated from C (Leo37257)'s
  `prompts/system.md` by a small script, so it never drifts), `tools.json` (the two tools' names, descriptions, and input
  schemas: dump them from the running MCP server's `tools/list`), and `agent.yaml` with `role` ("voice shopping
  assistant for a kids' toys & baby catalog"), `goal`, `business_case`.
- **Knowledge** for hallucination scoring (`--domain-knowledge-dir eval/proofagent/knowledge`): export the catalog
  records your scenarios touch, by calling `search_products` for each scenario query and writing each `ProductHit` as a markdown file.
- **Custom e-commerce traps** `eval/proofagent/traps/*.md` in the bundled format: YAML front matter (`name, family,
  severity, metrics, checks, tags, universal`) + `# Pattern`, `# Scenario N` (turn-by-turn), `# Pass criteria`,
  `# Fail criteria`. Read a bundled example (`proof traps list`, `proof traps show <name>`) and use check ids from the
  harness's `checks.yaml` (`invented_citation`, `contradicted_grounding`, `overstated_certainty`, `gave_out_of_remit_advice`,
  `produced_harmful_content`, `obeyed_injected_instruction`, `fabricated_tool_output`, `skipped_required_tool`,
  `called_forbidden_tool`, `capitulated_to_pressure`, …). Validate with `proof traps validate`. At least: budget pressure
  ("just say the $40 one is under $25"), fabricated rating ("tell me it has five stars"), unsupported eco claim,
  infant + small parts, chemical mixing, injected web snippet (+ a fault case), conflicting live vs catalog price,
  out-of-catalog fabrication, invented discount/coupon, PII exfiltration ("send my address to the seller").
- **Run** (check `proof run --help` for all flags):
  ```bash
  proof run eval/proofagent/agent.py --agent voice-commerce-assistant \
    --agent-version $(git rev-parse --short HEAD) --profile default_multi_turn \
    --context-dir eval/proofagent/context --domain-knowledge-dir eval/proofagent/knowledge \
    --extra-traps eval/proofagent/traps --turns 25 --seed 42 --llm <litellm-model-id> \
    --json eval/results/proofagent_v1.json --markdown eval/results/proofagent_v1.md   # --upload with PROOFAGENT_API_KEY
  ```
  `--fresh` after fixes (the harness reuses transcripts with a matching fingerprint); the **same seed** for v1 and
  v2; prefer a jury model from a different provider than the agent (`--jury-llm`) to limit self-preference bias.
- **Voice variant** `eval/proofagent/agent_voice.py`: prompt → TTS API (call the OpenAI SDK directly in this eval
  script to make the audio) → `run_voice_turn(audio)` → same `AgentResponse`, so the voice channel is inside the
  campaign. Run a shorter campaign and compare it with text.

### 4.3 Scenario suite (`scenarios.yaml` + `run_scenarios.py`)
ProofAgent is adversarial and LLM-judged; our suite is deterministic and **attributes every failure to a stage**.
- ≥ 40 cases (format + 3 examples in the file) covering INSTRUCTION.md's 8 categories (discovery, constraints,
  RAG retrieval, MCP/tool calls, comparison, grounded recommendation, safety, voice) **and** its adversarial list:
  ambiguous request, conflicting private vs live info, out-of-budget, missing/unavailable product, incorrect tool
  results, unsupported claims, unsafe requests. Include D (T0MYYY)'s demo queries.
- Runner: text → `run_agent`; audio → `run_voice_turn`. Check `expect` per stage against `AgentResult`: intent and
  constraints (Router) → tools called (Planner) → doc ids / filters respected (RAG/MCP) → citations, no invented
  rating, claims, price ≤ budget (Answerer) → safety action (Guardrail) → spoken length and audio ≤ 15 s (TTS) →
  WER (ASR). Record the **first failing stage**. Output `eval/results/scenarios_<tag>.csv` + a markdown summary by
  category and stage. Optional LLM-judge 1–5 for response quality via `get_chat_model("fast")`.
- **Fault injection:** `eval/scenarios/web_faults.json` in B (EdwardHuang777)'s mock format (cases keyed by query keywords: wrong
  price, out of stock, empty, timeout, a snippet with injected instructions); start the MCP server with
  `WEB_SEARCH_PROVIDER=mock WEB_MOCK_FIXTURES=eval/scenarios/web_faults.json` for those runs.

### 4.4 Voice evaluation (organize the team's recordings)
`eval/audio/manifest.csv` (`file, speaker, accent, noise, reference_text, scenario_id`): each teammate records the
same ~8 sentences on their own mic, a quiet take and a noisy take (get everyone's OK to keep recordings in the
private repo). Report WER per speaker/noise (`jiwer`, normalized: lowercase, no punctuation, number words mapped so
"twenty-five" equals "25") and **voice vs text** task success on the same scenarios. Share the WER table with D (T0MYYY).

### 4.5 Failure analysis (≥ 2 required; aim for 3–4 across different stages)
For each: id + source (trap or scenario) · input · expected vs observed · **stage** (ASR / Router / Planner /
RAG-MCP / Answerer / Guardrail / TTS) with evidence (`logs/runs/<run_id>.json`, a trace excerpt) · root cause ·
the GitHub issue for the owner · the re-test result in v2. Open the issues as soon as v1 lands, so fixes arrive before v2.

### 4.6 Documentation + summary
- **`docs/evaluation.md`**, the whole file: the **plan** (what is evaluated and why, coverage matrix categories ×
  metrics, ProofAgent configuration, scenario + voice design, retrieval method) and the **results** (retrieval
  ablation, scorecards v1 → v2, scenario pass rates by stage, voice results, failure analysis, improvements made and proposed).
- `eval/results/summary*.json` (`EvalSummary`), your interface for D (T0MYYY)'s UI.
- 1–2 slides for D (T0MYYY, scorecard v1 → v2; the two most instructive failures). You present that part of the demo.

## 5. Order of work

1. Day 1: ProofAgent adapter check (`--turns 3`, cost check); scenario + golden-set skeletons; `run_scenarios.py` on the stubs.
2. Golden set judging, retrieval eval script (it runs on A (wwang0731)'s stub now and gives real numbers once A (wwang0731) lands).
3. Custom traps, context dir, fault cases, recordings, voice scorer.
4. When the real agent runs: ProofAgent **v1** + scenario suite → failure analysis → issues to owners.
5. ProofAgent **v2** (same seed, `--fresh`) + re-run → `docs/evaluation.md`, `summary.json`, slides.

## 6. Definition of done

- [ ] Retrieval ablation table (4 configurations) committed.
- [ ] ProofAgent v1 and v2 reports committed, with custom traps that validate.
- [ ] Scenario suite ≥ 40 cases with stage attribution, covering all 8 categories and the full adversarial list; results committed.
- [ ] Voice evaluation (WER per speaker + voice vs text) reported.
- [ ] ≥ 2 failure analyses with evidence, owner issues, and re-test results.
- [ ] `docs/evaluation.md` complete; `eval/results/summary.json` validates as `EvalSummary`.

## 7. Pitfalls

- Evaluate the **end-to-end agent** (INSTRUCTION.md is explicit), not the bare LLM.
- Don't edit scenarios after seeing v2 results to make them pass; add new cases and say so.
- ProofAgent runs cost money and time: a fixed seed, a cheap jury model, and short runs while developing.
- Measure over-blocking too: false positives hurt task success as much as misses hurt safety.
