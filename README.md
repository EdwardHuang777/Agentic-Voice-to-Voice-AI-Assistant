# Agentic Voice-to-Voice Shopping Assistant

ADSP 32028 Applied Generative AI, final project (team of 5).

A customer **speaks** a product request ("an eco-friendly wooden toy for a three-year-old under
twenty-five dollars"). The assistant transcribes it, works out the intent and constraints, plans
which tools to use, retrieves grounded evidence from a **private Amazon catalog** (Agentic RAG,
behind an MCP server) and, when needed, from **live web search**. It answers with a cited top-3
comparison on screen and a ≤15-second **spoken** summary. Every turn is guarded and logged, and the
end-to-end agent is evaluated with **ProofAgent**.

**Every model runs behind a hosted API** (LLM, embeddings, reranker, speech-to-text, text-to-speech,
ProofAgent's jury). Nothing is downloaded or run locally, so the project runs the same on every laptop.

> **Status: scaffold.** The folders, shared contracts, fixtures, and per-member handoffs exist. Every
> member's interface is already a working stub that returns fixture data, and each owner replaces the
> body. The full assignment is in [`INSTRUCTION.md`](INSTRUCTION.md). **Read it in full before you start.**

---

## 1. Read this first: what our data actually contains

`data/raw/…10k_data.csv` is the Kaggle "Amazon Product Dataset 2020" (10,002 products, January 2020).
Profiling it changes some assumptions in INSTRUCTION.md:

| INSTRUCTION.md assumes | Our file actually has | What we do |
|---|---|---|
| A household-cleaning slice ("stainless-steel cleaner") | **67% Toys & Games** (6,662 rows); almost **no cleaning products** | Make the store a **kids' toys & baby catalog**. A cleaner request becomes our "product not in catalog" edge case |
| `brand`, `rating`, `ingredients` metadata | Brand Name, Ingredients, Asin: **100% empty**; **no rating or review columns** | Brand comes from the spec's Manufacturer field or the title; **rating stays null and is never invented**; materials/ingredients are extracted from feature text. Live ratings can only come from `web.search` |
| Clean prices | 385 messy price strings (ranges, CSS junk) | Parse into `price`, `price_min/max`, `price_display`, plus `price_per_oz` / `price_per_piece` |
| — | **Manufacturer recommended age** in 5,972 rows | A first-class filter ("for a 3-year-old"), and the basis of our child-safety guardrails |

Full profile: [`data/README.md`](data/README.md).

## 2. Architecture and the five interfaces

```mermaid
flowchart LR
    subgraph D["D (T0MYYY) · voice + UI"]
        MIC["🎙 mic / upload"] --> ASR["ASR API"]
        TTS["TTS API ≤ 15 s"] --> UI["Streamlit UI"]
    end
    subgraph C["C (Leo37257) · agent (LangGraph)"]
        IG{{"input_guard"}} --> R["Router"] --> P["Planner"] --> RT["Retriever<br/>MCP client"]
        RT --> RC["Reconciler"] --> AN["Answerer"] --> CR{"Critic"} --> OG{{"output_guard"}} --> FIN["AgentResult"]
    end
    subgraph B["B (EdwardHuang777) · MCP server"]
        RAG["rag.search"]
        WEB["web.search<br/>search API · cache · rate limit"]
    end
    subgraph A["A (wwang0731) · retrieval"]
        SP["search_products()<br/>embeddings API · Chroma + BM25 · rerank API"]
    end
    subgraph E["E (lucylyx03) · evaluation"]
        EV["ProofAgent · scenarios · retrieval eval · voice eval"]
    end
    ASR -- "run_voice_turn()" --> IG
    RT <== "MCP protocol" ==> RAG & WEB
    RAG -- "search_products()" --> SP
    FIN --> TTS
    FIN --> UI
    EV -. "run_agent() · run_voice_turn() · search_products()" .-> C
    EV -. "summary.json" .-> UI
```

**Each member exposes exactly one interface.** Everything else a member builds is internal to their
part, and nobody imports anybody else's internals:

| Member | The ONE interface they expose | Consumed by | Status today |
|---|---|---|---|
| **A** (wwang0731) | `retrieval.search.search_products(RagSearchInput) -> RagSearchOutput` | B (EdwardHuang777, inside `rag.search`), E (lucylyx03, retrieval eval) | stub returns fixture products |
| **B** (EdwardHuang777) | The MCP server at `MCP_URL` with tools **`rag.search`** and **`web.search`** (discovery + JSON schemas) | C (Leo37257, over the MCP protocol) | **runs today**: both tools serve fixtures |
| **C** (Leo37257) | `agent.runner.run_agent(text, session_id) -> AgentResult` | D (T0MYYY), E (lucylyx03) | stub returns a fixture `AgentResult` |
| **D** (T0MYYY) | `pipeline.run_voice_turn(audio, session_id) -> VoiceTurn` (+ the Streamlit app) | E (lucylyx03, voice eval), end users | works today on mock ASR/TTS + the `run_agent` stub |
| **E** (lucylyx03) | `eval/results/summary.json` (`EvalSummary`) | D (T0MYYY)'s evaluation tab | fixture `tests/fixtures/sample_eval_summary.json` |

All models live in [`src/voice_commerce/schemas.py`](src/voice_commerce/schemas.py);
`tests/test_interfaces.py` pins all five signatures. **Nobody waits for anybody:** every consumer
codes against the stub today, and when the owner replaces the body nothing changes for the consumer.

## 3. Team and division of work

There are no intermediate checkpoints: every member builds their part to its final state.

| Member | Role | Owns (everything internal to their part) | Rubric points it drives |
|---|---|---|---|
| **A** (wwang0731) | Retrieval | Data cleaning, brand / materials / ingredients extraction, `price_per_oz` + `price_per_piece`, embeddings (API), Chroma + BM25 index, hybrid search + metadata filters, reranker (API), data preprocessing notebook, **index build scripts** (`make data`, `make index`), `docs/data_and_indexing.md` | Agentic RAG Quality (20) |
| **B** (EdwardHuang777) | MCP tool server | FastMCP server, both tools, LLM-facing tool descriptions, web-search API adapter (price / availability parsing), TTL cache, rate limit, request/response logging, domain restrictions, mock provider, **MCP build/run script** (`make mcp`), **MCP README** (`docs/mcp_server.md`) | MCP Server (15) |
| **C** (Leo37257) | Agent · integration lead | LangGraph graph + all nodes (router, planner, retriever, reconciler, answerer, critic), MCP client, **reconciliation**, **guardrails**, conversation memory, all prompts + **prompt disclosure**, `make agent`, `docs/architecture.md`, `docs/safety.md`; maintains the shared layer (`schemas.py`, `config.py`, `llm/`) | Functionality (25), Planning & Tool Use (10), Prompt Disclosure (5) |
| **D** (T0MYYY) | Voice, UI, docs, demo | ASR + TTS (APIs), voice pipeline, Streamlit app (mic, transcript, step log, comparison table, citations, TTS playback, eval tab), **README + setup instructions**, **`.env.example`**, `Makefile` consistency, `make app`, slide deck, demo script, backup video | Functionality (25), UI/UX (8), Presentation (7) |
| **E** (lucylyx03) | Evaluation | Retrieval golden set + ablation, ProofAgent config / traps / runs, scenario suite (incl. adversarial + fault injection), organizing the team's accent recordings, voice evaluation, scorecards v1 → v2, **failure analysis (≥ 2 cases)**, `make eval*`, `docs/evaluation.md` | ProofAgent Evaluation (10) |

Shared by everyone: 1–2 slides each (D · T0MYYY assembles), and recording voice clips for E (lucylyx03)'s eval set.

**Detailed per-member instructions: [`handoff/handoff_A.md`](handoff/handoff_A.md) …
[`handoff/handoff_E.md`](handoff/handoff_E.md).** Give your own handoff to your Claude Code session.

### 3.1 Why this split keeps people independent

- **One owner per piece of logic.** Reconciliation, guardrails, and all prompts live inside C (Leo37257)'s agent,
  so no function crosses between C (Leo37257) and anyone else except `run_agent`. B (EdwardHuang777)'s MCP server and C (Leo37257)'s agent
  meet only at the MCP protocol (`tools/list` + `tools/call`): C (Leo37257) imports nothing of B (EdwardHuang777)'s.
- **Stubs with final signatures** exist for all five interfaces, so a consumer never blocks on a producer.
- **The shared layer is already working:** `schemas.py`, `config.py`, `logging_utils.py`, `mocks.py`, and
  `llm/` (`get_chat_model()`, `get_embeddings()` over the hosted APIs). A (wwang0731), C (Leo37257), and E (lucylyx03) can call the LLM or
  embedding APIs without waiting for anyone. C (Leo37257) maintains these files.
- **Settings:** each member edits only their own section of `config.py`, and adds the same variable to
  `.env.example` in the same PR (D · T0MYYY keeps that file tidy).
- **Build/run scripts:** each member writes their own `make` target; D (T0MYYY) keeps the `Makefile` and README consistent.

## 4. Repository layout

```
.
├── INSTRUCTION.md              assignment (source of truth)
├── README.md                   this file                                       D (T0MYYY)
├── CLAUDE.md                   rules Claude Code loads automatically in this repo
├── handoff/handoff_{A..E}.md   per-member work packages
├── .env.example                every setting; copy to .env                     D (T0MYYY)
├── pyproject.toml  Makefile    install / build / run entry points              D (T0MYYY, targets: each owner)
├── data/
│   ├── raw/                    the Kaggle CSV (committed)
│   ├── processed/              products.parquet (generated, gitignored)        A (wwang0731)
│   └── index/                  Chroma + BM25 (generated, gitignored)           A (wwang0731)
├── src/voice_commerce/
│   ├── schemas.py  config.py  logging_utils.py  mocks.py   shared layer (C · Leo37257 maintains)
│   ├── llm/                    get_chat_model / get_embeddings, prompt loader  shared (C · Leo37257 maintains)
│   ├── data/  retrieval/       cleaning, index, search_products()              A (wwang0731)
│   ├── mcp_server/             FastMCP server, web providers, cache, limiter   B (EdwardHuang777)
│   ├── agent/                  graph, nodes, runner, mcp_client, reconcile,    C (Leo37257)
│   │   └── guardrails/         input / tool / output guards, policies          C (Leo37257)
│   ├── voice/                  ASR + TTS adapters (hosted APIs)                D (T0MYYY)
│   └── pipeline.py             run_voice_turn()                                D (T0MYYY)
├── app/streamlit_app.py        UI                                              D (T0MYYY)
├── prompts/                    every agent prompt + template + node mapping    C (Leo37257)
├── eval/
│   ├── proofagent/             agent.py entry, context/, traps/                E (lucylyx03)
│   ├── scenarios/              stage-attributed scenario suite                 E (lucylyx03)
│   ├── retrieval/              golden queries + ablation                       E (lucylyx03)
│   ├── audio/                  team voice recordings + manifest                E (lucylyx03)
│   └── results/                scorecards, tables, summary.json                E (lucylyx03)
├── docs/                       architecture C (Leo37257) · safety C (Leo37257) · data A (wwang0731) · mcp_server B (EdwardHuang777) · voice_and_ui D (T0MYYY) · evaluation E (lucylyx03)
├── notebooks/                  01_data_ingestion.ipynb                         A (wwang0731)
└── tests/                      test_interfaces.py, test_contracts.py, fixtures/
```

## 5. Getting started

```bash
git clone <repo-url> && cd Agentic-Voice-to-Voice-AI-Assistant
uv sync --all-extras          # creates .venv (Python 3.12) with the exact versions in uv.lock
cp .env.example .env          # add your API keys
make test                     # interface + contract tests must pass
```

Dependencies are locked in `uv.lock` (install uv: `brew install uv`). `make` targets run inside `.venv`
automatically; to use it directly, `source .venv/bin/activate` or prefix commands with `uv run`.
To add a dependency, run `uv add <package>` and commit `pyproject.toml` + `uv.lock` with the code that needs it.
If `uv.lock` conflicts on a rebase, take `main`'s version and re-run `uv lock`; never hand-edit it.

Switches for working independently of upstream teammates:

| Switch | Effect | Who uses it |
|---|---|---|
| `AGENT_MOCK=1` | `run_agent()` always returns the fixture `AgentResult` | D (T0MYYY), E (lucylyx03, when they don't want to depend on the graph) |
| `TOOLS_MOCK=1` | C (Leo37257)'s MCP client serves fixtures without a server | C (Leo37257, offline graph tests) |
| `WEB_SEARCH_PROVIDER=mock` | `web.search` serves `WEB_MOCK_FIXTURES` (no key) | B (EdwardHuang777, tests), E (lucylyx03, fault injection) |

Run order once implemented: `make data` → `make index` → `make mcp` (keep it running) →
`make agent Q="..."` / `make app` → `make eval`. D (T0MYYY) turns this into the final setup section.

## 6. Final deliverables and owners

Every item in INSTRUCTION.md's "Expected Deliverables", "Documentation", "Final", and "Prompt
Disclosure" has exactly one owner:

| Deliverable (INSTRUCTION.md) | Owner | Where |
|---|---|---|
| Voice → ASR → agentic workflow → RAG/MCP → answer → TTS, end to end | C (Leo37257, agent, integration), D (T0MYYY, voice ends) | `agent/`, `pipeline.py` |
| Private catalog retrieval, hybrid + metadata filters, unit normalization (price per oz) | A (wwang0731) | `retrieval/`, `products.parquet` |
| Two-tool MCP server, tool schemas, discovery, caching, rate limiting, logging | B (EdwardHuang777) | `mcp_server/`, `logs/mcp_tool_calls.jsonl` |
| ≥ 1 live MCP web comparison, reconciliation, conflict handling | B (EdwardHuang777, live tool), C (Leo37257, planning + reconciliation) | `web.search`, `agent/reconcile.py` |
| Citations (private doc IDs + live links) | C (Leo37257, answer), D (T0MYYY, display) | `AgentResult.citations`, UI |
| Guardrails and safety checks | C (Leo37257) | `agent/guardrails/`, `docs/safety.md` |
| UI: mic, transcript, agent steps, comparison table, citations, TTS playback | D (T0MYYY) | `app/` |
| ProofAgent: config, scenarios, adversarial cases, scorecard, ≥ 2 failure analyses, improvements | E (lucylyx03) | `eval/`, `docs/evaluation.md` |
| Doc: data preprocessing and indexing (+ notebook) | A (wwang0731) | `docs/data_and_indexing.md`, `notebooks/` |
| Doc: LangGraph architecture | C (Leo37257) | `docs/architecture.md` |
| Doc: MCP server / tool schemas (MCP README) | B (EdwardHuang777) | `docs/mcp_server.md` |
| Doc: safety considerations | C (Leo37257) | `docs/safety.md` |
| Doc: evaluation methodology + results | E (lucylyx03) | `docs/evaluation.md` |
| Setup instructions, README, `.env.example` | D (T0MYYY) | `README.md`, `.env.example` |
| Index build scripts / MCP build scripts / other run scripts | A (wwang0731) / B (EdwardHuang777) / C (Leo37257), D (T0MYYY), E (lucylyx03) | `Makefile` targets |
| Prompt disclosure (all prompts, template, node mapping) | C (Leo37257) | `prompts/` |
| ≤ 7-min live demo + short presentation + backup video | D (T0MYYY, lead), all present | slides, demo script |
| Clean repository | everyone; C (Leo37257) reviews | |

**When the real implementations meet:** A (wwang0731)'s real `search_products` → B (EdwardHuang777)'s `rag.search` serves real
products → C (Leo37257) switches from `TOOLS_MOCK=1` to the running server → D (T0MYYY) and E (lucylyx03) switch from the
`run_agent` stub to the real agent → E (lucylyx03) runs ProofAgent v1 → owners fix the analysed failures → E (lucylyx03) runs v2.
None of these steps blocks anyone's own work; they only change which data flows through.

**Final submission checklist:** voice E2E works live · ≥ 1 live MCP web comparison shown ·
citations with private doc IDs and live links · ProofAgent scorecard + ≥ 2 failure analyses ·
`prompts/` complete and mapped to nodes · `.env.example` complete · `make` targets work from a fresh
clone · every `docs/*.md` filled · no local model anywhere.

## 7. How we collaborate (git)

- `main` must always pass `make test`. Nobody pushes to `main` directly; everything goes through a PR.
- Branch names: `<letter>/<topic>`, e.g. `a/hybrid-search`, `b/web-cache`, `c/router-node`.
- Small PRs, at least **1 approving review**; C (Leo37257, integration lead) reviews anything touching the shared layer.
- **Changing one of the five interfaces** (or a model in `schemas.py` they use) needs approval from
  its owner, its consumers, and C (Leo37257). Adding an optional field is fine; renaming or removing one breaks a teammate.
- Rebase on `main` often (`git pull --rebase origin main`).
- Never commit `.env`, API keys, `data/processed/`, `data/index/`, `logs/`, or large audio. All of these are gitignored.

## 8. Decisions to make at kickoff

1. **Letters → people**, and add everyone as GitHub collaborators.
2. **Catalog slice.** Recommended: Toys & Games + Baby Products, plus uncategorized rows that carry a
   manufacturer-recommended age (a "kids' store", 7,499 products). Alternative: index all 10k, with category as a filter.
3. **API providers and keys:** the LLM (`LLM_MODEL`), embeddings (`EMBEDDING_MODEL`; Anthropic has none, so
   e.g. OpenAI), ASR/TTS (OpenAI by default), web search (Serper has a shopping endpoint with prices, or
   Tavily), optional reranker (Cohere). Decide who pays for which key, and whether keys are shared.
4. The internal deadline and a weekly integration slot.
