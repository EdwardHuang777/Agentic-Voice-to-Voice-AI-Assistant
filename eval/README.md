# Evaluation (owner: E (lucylyx03))

| Path | What |
|---|---|
| `proofagent/agent.py` | Entry point for `proof run` (wraps `run_agent`, returns `AgentResponse` with tools + retrievals) |
| `proofagent/context/` | Agent definition for `--context-dir`: `system_prompt.md`, `tools.json`, `metadata.json` (role, goal, business case) |
| `proofagent/traps/` | Our e-commerce trap `.md` files for `--extra-traps` (validate with `proof traps validate`) |
| `scenarios/scenarios.yaml` | Our stage-attributed scenario suite (text + voice + adversarial) |
| `retrieval/golden_queries.jsonl` + `run_retrieval_eval.py` | Judged queries and the ablation over `search_products(mode=..., rerank=...)` (Recall@k, MRR, nDCG, filter violations) |
| `audio/` | Voice test clips (team recordings + TTS-generated, with transcripts for WER) |
| `results/` | Committed scorecards: ProofAgent JSON/Markdown reports, scenario results, retrieval tables, and **`summary.json`** (`EvalSummary`, rendered by D (T0MYYY)'s UI) |

See `handoff/handoff_E.md` for the commands and `docs/evaluation.md` for methodology and failure analysis.
