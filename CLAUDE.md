# CLAUDE.md: Agentic Voice-to-Voice Shopping Assistant

A five-person course project. Each member works with their own Claude Code session on one part of the system.

## Before doing anything

1. Read `INSTRUCTION.md` in full: it is the assignment and the grading rubric.
2. Read `README.md`: architecture, the five interfaces, team split, workflow.
3. Ask your human which member they are (A–E) if it isn't obvious, then read `handoff/handoff_<letter>.md`.
4. Read `src/voice_commerce/schemas.py`: every interface is typed with these models.

## Rules

- **Each member exposes exactly one interface** (README §2). Build everything else as internals of
  your own part. Never import another member's internals, and never re-implement another member's logic.
  Consume other parts only through their interface (or its stub/fixture).
- **Stay inside your member's owned paths** (README §3/§4 and your handoff). If something outside them
  must change, stop and tell your human.
- **Don't change an interface** (signature or the `schemas.py` models it uses) without its owner's,
  its consumers', and C (Leo37257)'s agreement. Adding an optional field is OK. Keep `tests/test_interfaces.py`
  passing, and update `tests/fixtures/` in the same PR.
- **API models only.** No local models: no local LLMs, Whisper, sentence-transformers, or local TTS.
  LLM and embedding calls go through `voice_commerce.llm` (`get_chat_model`, `get_embeddings`); ASR/TTS
  SDK calls live only in `voice/`, web-search API calls only in `mcp_server/`, and the reranker API only in
  `retrieval/rerank.py`. Every model/provider choice comes from `config.settings`.
- **No hard-coded prompts in Python.** Agent prompts live in `prompts/*.md` (C (Leo37257)'s template, listed in `prompts/README.md`).
- **Grounding:** the catalog has no ratings, no reviews, and no ingredients column. Never generate, mock,
  or default a rating, price, or product claim that isn't in retrieved evidence.
- **Secrets:** keys come from `.env` only. Never print, log, or commit them; `logging_utils.redact` helps.
- **Don't commit** generated data (`data/processed/`, `data/index/`), `logs/`, `.cache/`, or large audio.
- Work on a branch `<letter>/<topic>` and open a PR; never push to `main`. `make test` must pass first.

## Commands

```bash
uv sync --all-extras         # setup: .venv from uv.lock (Python 3.12); add deps with `uv add <pkg>`
make test                    # interface + contract tests
make data && make index      # build catalog + index (A · wwang0731)
make mcp                     # MCP server (B · EdwardHuang777), keep running for the agent
make agent Q="wooden toy for a 3 year old under 25"   # one text turn (C · Leo37257)
make app                     # Streamlit UI (D · T0MYYY)
make eval                    # ProofAgent (E · lucylyx03)
```
