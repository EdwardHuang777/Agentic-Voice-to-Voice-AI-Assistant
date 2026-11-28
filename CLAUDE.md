# CLAUDE.md: Agentic Voice-to-Voice Shopping Assistant

A five-person course project. Each member works with their own Claude Code session on one part of the system.

## Before doing anything

1. Read `INSTRUCTION.md` in full: it is the assignment and the grading rubric.
2. Read `README.md`: architecture, team split, workflow, kickoff decisions.
3. Ask your human which member they are (A–E) if it isn't obvious, then read `handoff/handoff_<letter>.md`.
4. Read `src/voice_commerce/schemas.py`: every cross-module boundary uses these models.

## Rules

- **Stay inside your member's owned paths** (README §3 and your handoff). If a task needs a change in
  someone else's folder, make the smallest change, say so in the PR description, and tell your human
  to ask that owner for review.
- **Contracts are shared.** Don't rename, remove, or retype fields in `schemas.py`, the MCP tool
  schemas, or public function signatures (`run_agent`, `search_products`, `transcribe`, `synthesize`,
  `check_*`) without the owners' agreement. Adding an optional field is OK. Update
  `tests/fixtures/` in the same PR.
- **Model-agnostic:** no provider SDK imports outside `src/voice_commerce/llm/` (LLM), `voice/` (ASR/TTS),
  and `mcp_server/web_search.py` (web providers). Every model/provider choice comes from `config.settings`.
- **No hard-coded prompts in Python.** LLM prompts live in `prompts/*.md`, follow the template in
  `prompts/README.md` (defined by C), are loaded with `voice_commerce.llm.prompts.load_prompt`, and
  are listed in its mapping table.
- **One owner per piece of logic.** Matching catalog ↔ web listings lives only in B's
  `tools/reconcile.py`; safety rules and safe-reply wording live only in E's `guardrails/`. C's graph
  nodes call those functions and route on their results. Don't re-implement them anywhere else.
- **Grounding:** the catalog has no ratings, no reviews, and no ingredients. Never generate, mock, or
  default a rating, price, or product claim that isn't in retrieved evidence.
- **Secrets:** keys come from `.env` only. Never print, log, or commit them; `logging_utils.redact` helps.
- **Don't commit** generated data (`data/processed/`, `data/index/`), `logs/`, or large audio.
- Work on a branch `<letter>/<topic>` and open a PR; never push to `main`.
- `make test` must pass before you open a PR. Add tests for what you build.

## Commands

```bash
pip install -e ".[dev]"      # setup (Python 3.12)
make test                    # contract + unit tests
make data && make index      # build catalog + index (A)
make mcp                     # MCP server (B), keep running for the agent
make agent Q="wooden toy for a 3 year old under 25"   # one text turn (C)
make app                     # Streamlit UI (D)
make eval                    # ProofAgent (E)
```

Dev switches in `.env`: `AGENT_MOCK=1` (fixture AgentResult), `TOOLS_MOCK=1` (fixture tool results), `WEB_SEARCH_PROVIDER=mock`.
