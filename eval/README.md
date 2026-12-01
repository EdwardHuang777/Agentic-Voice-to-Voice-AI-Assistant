# Evaluation (owner: E (lucylyx03))

| Path | What |
|---|---|
| `proofagent/agent.py` | Entry point for `proof run` (wraps `run_agent`, returns `AgentResponse` with tools + retrievals) |
| `proofagent/context/` | Agent definition for `--context-dir`: `system_prompt.md`, `tools.json`, `metadata.json` (role, goal, business case) |
| `proofagent/traps/` | Our e-commerce trap `.md` files for `--extra-traps` (validate with `proof traps validate`) |
| `scenarios/scenarios.yaml` | Our stage-attributed scenario suite (48 cases: text, voice, adversarial), run by `run_scenarios.py` (`make eval-scenarios`) |
| `retrieval/golden_queries.jsonl` + `run_retrieval_eval.py` | Judged queries and the ablation over `search_products(mode=..., rerank=...)` (Recall@k, MRR, nDCG, filter violations) |
| `audio/` | The team's voice recordings (5 speakers x 8 sentences x quiet/noisy = 80 clips), `manifest.csv` with the reference sentence of each, `speakers.csv`, `RECORDING.md` (what to record) |
| `run_voice.py` | WER per speaker / noise / sentence through `run_voice_turn`, and voice vs text for `voi-001` and `voi-002` (`make eval-voice`, needs `make mcp`) |
| `results/` | Committed scorecards: ProofAgent JSON/Markdown reports, scenario results, retrieval tables, and **`summary.json`** (`EvalSummary`, rendered by D (T0MYYY)'s UI) |

See `handoff/handoff_E.md` for the commands and `docs/evaluation.md` for methodology and failure analysis.
