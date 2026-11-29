# Voice Shopping Assistant

ADSP 32028 Applied Generative AI, final project (team of 5).

A voice-to-voice shopping assistant for a **kids' toys and baby products** catalog. You ask out loud, for example
*"Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars"*. The assistant transcribes
the request, works out what you need, searches a **private product catalog** (agentic RAG behind an MCP server),
checks **live prices** on the web when you ask for them, and answers with product cards, a cited comparison table
and a spoken summary of 15 seconds or less. Every turn passes safety checks, and the agent is evaluated with
**ProofAgent**.

![The chat UI](docs/superpowers/specs/assets/ui-current-dark.png)

## Features

- **Voice in, voice out.** Speech to text with ElevenLabs Scribe (word timestamps, catalog brand names as keyterms)
  and text to speech with ElevenLabs Flash, capped at 15 seconds. Typed questions get a text answer.
- **Agentic RAG over a private catalog.** Hybrid search (BM25 + vectors, optional reranker) with hard filters for
  budget, age and materials; the agent plans which tools to call and retries once when nothing matches.
- **Two-tool MCP server.** `rag.search` for the catalog and `web.search` for live listings, with caching and rate
  limits.
- **Live price reconciliation.** Live listings are matched to catalog products (SKU, then brand and title); a price
  difference over 10% or an out-of-stock listing is flagged.
- **Grounded, cited answers.** Every product fact cites a private document id (`amz-…`) or a live source (`W1`).
  Prices and products come from retrieved evidence, never from the model's own text, and a critic checks each answer.
- **Guardrails.** Unsafe requests (chemical mixing, weapons, self-harm, prompt injection) are blocked before any tool
  call; unsupported claims are removed from answers; child-safety warnings are added.
- **Chat UI.** A ChatGPT-style Streamlit app: one composer for typing, recording or attaching audio; product cards;
  the comparison table; source pills; a one-line, expandable log of the agent's steps; an evaluation page; light and
  dark mode.
- **Model-agnostic.** Every model and provider is a setting in `.env`; all models run behind hosted APIs.

## Architecture

```mermaid
flowchart TD
    U(["🎙️ Shopper asks by voice or text"])
    ASR("Speech to text · D<br/>ElevenLabs Scribe v3<br/>typed text skips this")

    subgraph AG["LangGraph agent · C"]
        IG("🛡️ Input guard<br/>blocks unsafe requests")
        RO("Router<br/>intent, budget, age, materials")
        PL("Planner<br/>LLM picks the tools")
        RE("Retriever<br/>MCP client")
        RC("Reconciler<br/>catalog vs live price")
        AN("Answerer<br/>cited answer + spoken summary")
        CR("✅ Critic<br/>checks prices and citations")
        OG("🛡️ Output guard")
    end

    subgraph MCP["MCP server · B"]
        RAG("rag.search")
        WEB("web.search<br/>cache, rate limit")
    end
    IDX[("Private catalog · A<br/>hybrid search + rerank")]
    WS(["Live web search API"])

    VIEW("Chat UI · D<br/>cards, comparison table, citations")
    TTS("Text to speech · D<br/>ElevenLabs Flash, ≤ 15 s")
    OUT(["Shopper sees and hears the answer"])
    EV("Evaluation · E<br/>ProofAgent + scenarios")

    U --> ASR --> IG --> RO --> PL --> RE --> RC --> AN --> CR --> OG
    CR -.->|revise once| AN
    RE <--> RAG
    RE <--> WEB
    RAG --> IDX
    WEB --> WS
    OG --> VIEW --> OUT
    OG --> TTS --> OUT
    EV -.->|runs the agent| RO
    EV -.->|summary.json| VIEW

    class ASR,VIEW,TTS ui
    class RO,PL,RE,RC,AN agent
    class IG,CR,OG guard
    class RAG,WEB mcp
    class IDX data
    class U,OUT,WS ext
    class EV eval
    classDef ui fill:#A5CFFC,stroke:#6196CF,color:#203040
    classDef agent fill:#5BE9AD,stroke:#1FAC78,color:#203040
    classDef guard fill:#F1C542,stroke:#B18D1A,color:#203040
    classDef mcp fill:#FDBD67,stroke:#C3831A,color:#203040
    classDef data fill:#92D4FC,stroke:#429CCE,color:#203040
    classDef ext fill:#C5CBD0,stroke:#7F96A6,color:#203040
    classDef eval fill:#FDB6AF,stroke:#CC7771,color:#203040
```

A turn runs through a LangGraph graph: **input guard → router → planner → retriever → reconciler → answerer →
critic → output guard**. The critic can send the answer back once for revision. Details:
[`docs/architecture.md`](docs/architecture.md) (agent), [`docs/mcp_server.md`](docs/mcp_server.md) (tools),
[`docs/data_and_indexing.md`](docs/data_and_indexing.md) (retrieval), [`docs/voice_and_ui.md`](docs/voice_and_ui.md)
(voice and UI), [`docs/safety.md`](docs/safety.md) (guardrails), [`prompts/README.md`](prompts/README.md)
(every prompt and the node it drives).

## The data

The catalog is the Kaggle **Amazon Product Dataset 2020** (10,002 products, January 2020). Two thirds of it is
Toys & Games and it has almost no cleaning products, so the store is a kids' toys and baby catalog: **7,495
products** after filtering and deduplication. Prices are the **January 2020 listing prices** and are labelled that
way; a live price is shown only when a live listing is confidently matched. The 2020 file has no ratings, so ratings
come from **Amazon Reviews 2023**, joined on ASIN (58% of products); the rest show "No rating" and nothing is
invented. A request for something we don't sell, such as a stainless-steel cleaner, gets an honest "not in our
catalog". Profile and cleaning rules: [`data/README.md`](data/README.md), [`docs/data_and_indexing.md`](docs/data_and_indexing.md).

## Quick start

Requirements: macOS or Linux, [uv](https://docs.astral.sh/uv/) (`brew install uv`). uv installs Python 3.12 and the
exact dependency versions from `uv.lock`.

```bash
git clone https://github.com/EdwardHuang777/Agentic-Voice-to-Voice-AI-Assistant.git
cd Agentic-Voice-to-Voice-AI-Assistant
uv sync --all-extras          # .venv with the locked dependencies
cp .env.example .env          # then add the API keys you have (see below)
make test                     # needs no keys
```

Build the catalog (once):

```bash
make enrich   # ~5 min: streams Amazon Reviews 2023 (~14 GB read, 15 MB kept) for ratings and review snippets
make data     # ~2 s:   products.parquet (7,495 products) + reviews.parquet
make index    # ~45 s:  embeddings + BM25 index; needs OPENAI_API_KEY (~$0.03), later runs reuse cached vectors
```

Run it, in two terminals:

```bash
make mcp      # the MCP server; keep it running
make app      # the UI at http://localhost:8501
```

`make agent Q="wooden toy for a 3 year old under 25"` runs one text turn from the command line.

### API keys

| Key | Needed for | Without it |
|---|---|---|
| `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` | The agent's LLM (`LLM_MODEL`) | Use `AGENT_MOCK=1` to see the UI with a sample answer |
| `OPENAI_API_KEY` | Embeddings for `make index` (`EMBEDDING_MODEL`) | Search falls back to BM25 keywords only |
| `ELEVENLABS_API_KEY` | Speech to text and text to speech | Set `ASR_PROVIDER=mock` and `TTS_PROVIDER=mock` |
| `SERPER_API_KEY`, `TAVILY_API_KEY` or `BRAVE_API_KEY` | Live web search (`WEB_SEARCH_PROVIDER`) | `WEB_SEARCH_PROVIDER=mock` serves sample listings |
| `COHERE_API_KEY` | Optional reranker (`RERANKER_MODEL`) | Reranking is off |

Keys are read from `.env` only; never commit it.

### Running without keys

| Setting | Effect |
|---|---|
| `AGENT_MOCK=1` | The agent returns a fixed sample answer: no LLM, no MCP server |
| `TOOLS_MOCK=1` | The agent uses sample tool results instead of the MCP server (it still calls the LLM) |
| `ASR_PROVIDER=mock`, `TTS_PROVIDER=mock` | Fixed transcript and silent audio, no ElevenLabs calls |
| `WEB_SEARCH_PROVIDER=mock` | `web.search` serves `tests/fixtures/web_mock.json` |

`AGENT_MOCK=1 make app` shows the whole UI with no keys at all.

## Configuration

Every setting lives in `.env` (copy `.env.example`); `tests/test_env_example.py` keeps the two in sync with
`src/voice_commerce/config.py`.

| Setting | Default | What it does |
|---|---|---|
| `LLM_MODEL` | `anthropic:claude-opus-5-5` | LLM for the agent, as a LangChain `provider:model` string |
| `LLM_MODEL_FAST` | empty | Cheaper model for the router and critic; empty means `LLM_MODEL` everywhere |
| `LLM_MAX_TOKENS` | `2048` | Max output tokens per LLM call |
| `LLM_REASONING_EFFORT` | empty | Set to `none` for OpenAI gpt-5 / gpt-6 models (function calling needs it) |
| `LLM_BASE_URL` | empty | Optional OpenAI-compatible gateway |
| `EMBEDDING_MODEL` | `openai:text-embedding-3-small` | Embedding model for the catalog index |
| `RAW_CSV` | `data/raw/…10k_data.csv` | The raw 2020 catalog |
| `PRODUCTS_PATH` | `data/processed/products.parquet` | Cleaned catalog |
| `INDEX_DIR` | `data/index` | Vector + BM25 index |
| `RETRIEVAL_MODE` | `hybrid` | `hybrid`, `vector` or `bm25` |
| `RERANKER_MODEL` | empty | e.g. `cohere:rerank-v3.5`; empty means off |
| `ENRICH_DIR` | `data/processed/amazon2023` | Amazon Reviews 2023 extract |
| `ENRICH_CATEGORIES` | `Toys_and_Games,Baby_Products` | Review categories to stream |
| `ENRICH_MAX_REVIEWS` | `5` | Review snippets kept per product |
| `REVIEWS_PATH` | `data/processed/reviews.parquet` | Review snippets table |
| `MCP_TRANSPORT` | `streamable-http` | `streamable-http` or `stdio` |
| `MCP_HOST`, `MCP_PORT` | `127.0.0.1`, `8765` | Where the MCP server listens |
| `WEB_SEARCH_PROVIDER` | `mock` | `serper`, `tavily`, `brave` or `mock` |
| `WEB_CACHE_TTL_S` | `180` | Seconds a web search result is cached |
| `WEB_RATE_LIMIT_PER_MIN` | `30` | Web searches allowed per minute |
| `WEB_ALLOWED_DOMAINS` | empty | Comma-separated allowlist; empty means any domain |
| `WEB_MOCK_FIXTURES` | `tests/fixtures/web_mock.json` | Listings served by the mock provider |
| `TOOLS_MOCK` | `0` | `1`: sample tool results, no MCP server |
| `GUARDRAIL_PROVIDER` | `rules` | `rules`, `llm` or `proofagent_nano` |
| `ASR_PROVIDER` | `elevenlabs` | `elevenlabs`, `openai` or `mock` |
| `ASR_MODEL` | empty | Empty means the provider default (`scribe_v3`, `gpt-4o-mini-transcribe`) |
| `TTS_PROVIDER` | `elevenlabs` | `elevenlabs`, `openai` or `mock` |
| `TTS_MODEL`, `TTS_VOICE` | empty | Empty means the provider default (`eleven_flash_v2_5` with voice `JBFqnCBsd6RMkjVDRZzb`) |
| `TTS_MAX_SECONDS` | `15` | Longer spoken answers are cut at a sentence boundary |
| `AGENT_MOCK` | `0` | `1`: the agent returns the sample answer |
| `LOG_DIR` | `logs` | Run logs, prompt log, guardrail log |

API keys: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `COHERE_API_KEY`, `SERPER_API_KEY`,
`TAVILY_API_KEY`, `BRAVE_API_KEY`, `PROOFAGENT_API_KEY`, `ELEVENLABS_API_KEY`.

## Evaluation

```bash
make eval             # ProofAgent run (adversarial multi-turn, LLM-judged)
make eval-scenarios   # our scenario suite; each failure is attributed to a stage
make eval-retrieval   # Recall@k / MRR / nDCG, hybrid vs vector vs BM25, rerank on/off
```

Method and results: [`docs/evaluation.md`](docs/evaluation.md). Scorecards and the summary the UI shows:
[`eval/results/`](eval/results/).

## Troubleshooting

| Symptom | Fix |
|---|---|
| "needs ELEVENLABS_API_KEY in .env" or a 401 from ElevenLabs | Add the key, or check it has the Speech to Text, Text to Speech and Voices permissions |
| ElevenLabs HTTP 429 | Quota used up: upgrade the plan, or set `ASR_PROVIDER=mock` / `TTS_PROVIDER=mock` |
| The agent answers with an apology | The LLM key is missing or the MCP server isn't running: check `.env`, start `make mcp` |
| The microphone button does nothing | Browsers allow the mic only on `localhost` or HTTPS; allow microphone access for the page |
| "Address already in use" | Another app holds port 8501 (UI) or 8765 (MCP): stop it, or change `MCP_PORT` / run `streamlit run app/streamlit_app.py --server.port 8502` |
| Search results look keyword-only | No index or no `OPENAI_API_KEY`: run `make index` (search falls back to BM25) |
| `uv: command not found` | `brew install uv` |

## Limitations

- Prices are January 2020 listing prices; a live price appears only when a live listing is confidently matched.
- The catalog covers kids' toys and baby products only; other requests get "not in our catalog".
- Ratings exist for about 58% of products (Amazon Reviews 2023); the rest show "No rating".
- Voice is fragment-based: record, then send. There is no live transcript and no wake word.
- English only.
- Every model is a hosted API, so the app needs network access and API keys (or the mock settings above).

## Team

| Member | GitHub | Role |
|---|---|---|
| A | `wwang0731` | Retrieval |
| B | `EdwardHuang777` | MCP tool server |
| C | `Leo37257` | Agent · integration lead |
| D | `T0MYYY` | Voice, UI, docs, demo |
| E | `lucylyx03` | Evaluation |

The full assignment is in [`INSTRUCTION.md`](INSTRUCTION.md).

---

# Team process (for contributors)

How we split and run the work. Sections are numbered because `CLAUDE.md` and the handoffs refer to them.

## 1. Read this first: what our data actually contains

See [The data](#the-data) above; the full profile is in [`data/README.md`](data/README.md).

## 2. Architecture and the five interfaces

The diagram is in [Architecture](#architecture) above.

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

See [Quick start](#quick-start) above.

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
