# Agentic Voice-to-Voice Shopping Assistant

ADSP 32028 Applied Generative AI, final project (team of 5).

A customer **speaks** a product request ("an eco-friendly wooden toy for a three-year-old under
twenty-five dollars"). The assistant transcribes it, works out the intent and constraints, plans
which tools to use, retrieves grounded evidence from a **private Amazon catalog** (Agentic RAG,
behind an MCP server) and, when needed, from **live web search**. It answers with a cited top-3
comparison on screen and a ≤15-second **spoken** summary. Every turn is guarded and logged, and the
end-to-end agent is evaluated with **ProofAgent**.

> **Status: scaffold.** The folders, shared contracts, fixtures, mocks, and per-member handoffs exist.
> The components are stubs that their owners implement. The full assignment is in
> [`INSTRUCTION.md`](INSTRUCTION.md). **Read it in full before you start.**

---

## 1. Read this first: what our data actually contains

`data/raw/…10k_data.csv` is the Kaggle "Amazon Product Dataset 2020" (10,002 products, January 2020).
Profiling it changes some assumptions in INSTRUCTION.md:

| INSTRUCTION.md assumes | Our file actually has | What we do |
|---|---|---|
| A household-cleaning slice ("stainless-steel cleaner") | **67% Toys & Games** (6,662 rows); almost **no cleaning products** | Make the store a **kids' toys & baby catalog**. A cleaner request becomes our "product not in catalog" edge case |
| `brand`, `rating`, `ingredients` metadata | Brand Name, Ingredients, Asin: **100% empty**; **no rating or review columns** | Brand comes from the spec's Manufacturer field or the title; **rating stays null and is never invented**; materials (wood, BPA-free, non-toxic…) are extracted from feature text. Live ratings can only come from `web.search` |
| Clean prices | 385 messy price strings (ranges, CSS junk) | Parse into `price`, `price_min/max`, `price_display` |
| — | **Manufacturer recommended age** in 5,972 rows | A first-class filter ("for a 3-year-old"), and the basis of our child-safety guardrails |

Full profile: [`data/README.md`](data/README.md).

## 2. Architecture

```mermaid
flowchart LR
    MIC["🎙 mic / upload"] --> ASR["ASR<br/>faster-whisper"]
    ASR --> IG{{"input_guard"}}
    IG -- block --> FIN
    IG -- allow --> R["Router<br/>intent + constraints"]
    R -- clarify / out of scope --> FIN
    R --> P["Planner<br/>tool selection"]
    P --> RT["Retriever<br/>MCP client"]
    RT <-- "rag.search" --> MCP[("MCP server<br/>2 tools")]
    RT <-- "web.search" --> MCP
    MCP --- VDB[("Chroma + BM25<br/>Amazon 2020 catalog")]
    MCP --- WEB[("Serper / Tavily<br/>TTL cache, rate limit")]
    RT --> RC["Reconciler<br/>SKU / brand / title match"]
    RC --> A["Answerer<br/>top-3 + citations"]
    A --> CR{"Critic<br/>grounding check"}
    CR -- revise once --> A
    CR --> OG{{"output_guard"}}
    OG --> FIN["finalize → AgentResult"]
    FIN --> UI["Streamlit UI<br/>transcript · steps · table · citations"]
    FIN --> TTS["TTS ≤ 15 s"] --> UI
    FIN -.-> EV["ProofAgent + scenario suite"]
```

Every component talks to the others only through the Pydantic models in
[`src/voice_commerce/schemas.py`](src/voice_commerce/schemas.py). The key boundaries:

| Boundary | Function | Produced by → used by |
|---|---|---|
| Catalog search | `retrieval.search.search_products(RagSearchInput) -> RagSearchOutput` | A → B |
| MCP tools | `rag.search`, `web.search` over streamable HTTP (or stdio) | B → C |
| Tool client | `tools.client.ToolClient.rag_search / web_search / list_tools` | B → C |
| Reconciliation | `tools.reconcile.reconcile(hits, web) -> list[Reconciliation]` | B → C |
| Guardrails | `check_input`, `check_tool_call`, `check_tool_result`, `check_output` → `SafetyDecision` | E → C |
| Agent | `agent.runner.run_agent(text, session_id) -> AgentResult` | C → D, E |
| Voice | `voice.asr.transcribe(audio) -> Transcript`, `voice.tts.synthesize(text) -> SpeechAudio` | D → D, E |
| Voice turn | `pipeline.run_voice_turn(audio, session_id) -> VoiceTurn` | D → D, E |

## 3. Team and division of work

There are no intermediate checkpoints: every member builds their part to its final state.

| Member | Role | Owns | Deliverables | Rubric points it drives |
|---|---|---|---|---|
| **A** | Data & Retrieval | `src/voice_commerce/data/`, `retrieval/`, `notebooks/`, `eval/retrieval/`, `docs/data_and_indexing.md` | Data preprocessing notebook; cleaned `products.parquet` incl. **price normalization (price per ounce, price per piece)**; embeddings + Chroma/BM25 index; **hybrid search with metadata filters** (+ optional reranker); **index build scripts** (`make data`, `make index`); retrieval ablation, written into `docs/evaluation.md` | Agentic RAG Quality (20) |
| **B** | MCP & Tools | `src/voice_commerce/mcp_server/`, `tools/`, `prompts/tool_instructions.md`, `docs/mcp_server.md` | One MCP server with **`rag.search` + `web.search`**; discovery + JSON schemas; TTL cache, rate limit, JSONL audit log; web provider adapters + mock/fault injection; tool client; the **`reconcile()` matching function** (SKU / brand / title similarity + conflict flags); **MCP build/run script** (`make mcp`); **MCP README** (`docs/mcp_server.md`) | MCP Server (15), part of Planning & Tool Use (10) |
| **C** | Agent Orchestration · **integration lead** | `src/voice_commerce/agent/`, `llm/`, `config.py`, `schemas.py`, `prompts/` (template, mapping, and agent prompts), `docs/architecture.md` | LangGraph graph: Router → Planner → Retriever → Reconciler → Answerer ↔ Critic, with multi-turn memory; **wires** B's `reconcile()` and E's `check_*()` into the graph (writes no matching or safety logic); model-agnostic LLM factory; `run_agent()`; **prompt template + prompt disclosure**; architecture doc + LangGraph diagram; keeps `main` green | Functionality (25), Planning & Tool Use (10), Prompt Disclosure (5) |
| **D** | Voice & UI · **demo + docs lead** | `src/voice_commerce/voice/`, `pipeline.py`, `app/`, `docs/voice_and_ui.md`, **`README.md`, `.env.example`, `Makefile`** | Whisper ASR with timestamps; TTS ≤15 s; Streamlit app (mic, transcript, step log, comparison table, citations, TTS playback, eval tab); **README with setup instructions**; **`.env.example`**; `make app`; ≤7-min demo script + backup recording; assembles the slides | Functionality (25), UI/UX (8), Presentation (7) |
| **E** | Safety & Evaluation | `src/voice_commerce/guardrails/`, `prompts/guard_*.md`, `eval/` (except `eval/retrieval/`), `docs/safety.md`, `docs/evaluation.md` | The **guardrail functions** `check_input / check_tool_call / check_tool_result / check_output` + `safe_reply` (all safety rules and wording); ProofAgent integration, custom e-commerce traps, scorecards v1 → v2; stage-attributed scenario suite incl. voice + adversarial; **failure analysis (≥ 2 cases)**; `docs/evaluation.md` (evaluation plan + results, with A's retrieval section); `docs/safety.md`; `make eval` | ProofAgent Evaluation (10), safety parts of Functionality |

Shared by everyone: each member writes their own `docs/*.md` section and 1–2 slides (D assembles
them), and records voice clips for the eval set (five people give five accents for free).

**Detailed per-member instructions: [`handoff/handoff_A.md`](handoff/handoff_A.md) …
[`handoff/handoff_E.md`](handoff/handoff_E.md).** Give your own handoff to your Claude Code session.

### 3.1 Boundaries that are easy to implement twice

| Topic | Who writes the logic | Who only calls it | Rule |
|---|---|---|---|
| Private ↔ live reconciliation | **B**: `tools/reconcile.py::reconcile(hits, web) -> list[Reconciliation]` (all SKU / brand / title matching and conflict detection) | **C**: the `reconciler` node calls it, then decides which price to *display* | C writes no matching code. The stub already has the final signature (returns `[]` until B is done) |
| Guardrails | **E**: `guardrails.check_input`, `check_tool_call`, `check_tool_result`, `check_output`, `safe_reply` (all rules, keyword lists, reply wording) | **C**: the `input_guard` / `output_guard` nodes and the retriever's tool checks call them and route on `SafetyDecision.action` | C adds no safety rules. The functions already exist as pass-through stubs with final signatures, so C wires them on day 1 and E fills them in |
| Answer checks | **C**'s `critic` node: grounding, citations, prices, budget/age, no invented ratings. **E**'s `check_output`: safety / health / eco claims and certifications, dangerous advice, child-safety warnings, secrets/PII | the graph | Neither re-checks the other's list |
| Prompts | **C** (system, router, planner, answerer, critic), **B** (`tool_instructions.md`), **E** (`guard_*.md`) | the nodes, via `load_prompt()` | **C publishes the prompt template in `prompts/README.md` in the first hour**; every file starts with a header naming its node/tool. C is accountable for Prompt Disclosure |
| Settings | whoever needs a new setting | everyone | Add it to `config.py` **and** `.env.example` in the same PR. C reviews `config.py`; D keeps `.env.example` complete and commented |
| Build / run scripts | each owner writes their own `make` target: A `data` + `index`, B `mcp`, C `agent`, D `app`, E `eval*` | everyone | D keeps the `Makefile` and the README run instructions consistent |

## 4. Repository layout

```
.
├── INSTRUCTION.md              assignment (source of truth)
├── README.md                   this file                                       D
├── CLAUDE.md                   rules Claude Code loads automatically in this repo
├── handoff/handoff_{A..E}.md   per-member work packages
├── .env.example                every setting; copy to .env                     D
├── pyproject.toml  Makefile    install / build / run entry points              D (targets: each owner)
├── data/
│   ├── raw/                    the Kaggle CSV (committed)
│   ├── processed/              products.parquet (generated, gitignored)        A
│   └── index/                  Chroma + BM25 (generated, gitignored)           A
├── src/voice_commerce/
│   ├── schemas.py              ★ shared contracts (C gatekeeps)
│   ├── config.py               ★ all settings from env (C)
│   ├── logging_utils.py        JSONL audit logs, run dumps
│   ├── mocks.py                fixture-backed stand-ins (AGENT_MOCK / TOOLS_MOCK)
│   ├── data/                   CSV → products.parquet                          A
│   ├── retrieval/              index build, hybrid search, rerank              A
│   ├── mcp_server/             FastMCP server, web providers, cache, limiter   B
│   ├── tools/                  MCP client, reconcile()                         B
│   ├── llm/                    LLM factory, prompt loader                      C
│   ├── agent/                  LangGraph state, graph, nodes, runner           C
│   ├── guardrails/             check_input / tool / output, policies           E
│   ├── voice/                  ASR, TTS                                        D
│   └── pipeline.py             audio → ASR → agent → TTS                       D
├── app/streamlit_app.py        UI                                              D
├── prompts/                    every LLM prompt + template + node mapping      C (+B, E)
├── eval/
│   ├── proofagent/             agent.py entry, context/, traps/                E
│   ├── scenarios/              stage-attributed scenario suite                 E
│   ├── retrieval/              golden queries                                  A
│   ├── audio/                  voice test clips                                D + E
│   └── results/                committed scorecards and tables                 E, A
├── docs/                       architecture C · data A · mcp_server B · voice_and_ui D · safety E · evaluation E (+A)
├── notebooks/                  01_data_ingestion.ipynb                         A
└── tests/                      pytest + fixtures/ (contract fixtures, web mock)
```

## 5. Getting started

```bash
git clone <repo-url> && cd Agentic-Voice-to-Voice-AI-Assistant
conda create -n v2v python=3.12 -y && conda activate v2v    # or reuse the course env
pip install -e ".[dev]"
cp .env.example .env                                         # add your keys
make test                                                    # contract tests must pass
```

The `.env` dev switches let you work before your upstream teammates have finished:

| Switch | Effect | Who needs it |
|---|---|---|
| `AGENT_MOCK=1` | `run_agent()` returns the fixture `AgentResult` | D (UI), E (eval harness) |
| `TOOLS_MOCK=1` | `ToolClient` returns fixture catalog/web results without MCP | C (graph) |
| `WEB_SEARCH_PROVIDER=mock` | `web.search` serves `tests/fixtures/web_mock.json` (no key) | B, C, E (fault injection) |

Run targets (implemented by their owners): `make data` → `make index` → `make mcp` (keep it
running) → `make agent Q="..."` / `make app` → `make eval`. D turns this into the final setup section.

## 6. Final deliverables and owners

Every item in INSTRUCTION.md's "Expected Deliverables", "Documentation", "Final", and "Prompt
Disclosure" has exactly one owner:

| Deliverable (INSTRUCTION.md) | Owner | Where |
|---|---|---|
| Voice → ASR → agentic workflow → RAG/MCP → answer → TTS, working end to end | C (integration), D (voice ends) | `agent/`, `pipeline.py` |
| Private Amazon catalog retrieval, hybrid + metadata filters | A | `retrieval/` |
| Unit normalization (price per ounce / per piece) | A | `products.parquet`, `ProductHit` |
| Two-tool MCP server, tool schemas, discovery, caching, logging | B | `mcp_server/`, `logs/mcp_tool_calls.jsonl` |
| At least one live MCP web comparison + reconciliation | B (`reconcile`), C (graph + display) | `tools/reconcile.py`, `agent/nodes/reconciler.py` |
| Citations (private doc IDs + live links) | C (answer), D (display) | `AgentResult.citations`, UI |
| Guardrails and safety checks | E (logic), C (wiring) | `guardrails/`, graph nodes |
| UI: mic, transcript, agent steps, comparison table, citations, TTS playback | D | `app/` |
| ProofAgent: config, scenarios, adversarial cases, scorecard, ≥ 2 failure analyses, improvements | E | `eval/`, `docs/evaluation.md` |
| Doc: data preprocessing and indexing (+ notebook) | A | `docs/data_and_indexing.md`, `notebooks/01_data_ingestion.ipynb` |
| Doc: LangGraph architecture | C | `docs/architecture.md` |
| Doc: MCP server / tool schemas (MCP README) | B | `docs/mcp_server.md`, `docs/schemas/` |
| Doc: safety considerations | E | `docs/safety.md` |
| Doc: evaluation methodology (plan + results, incl. retrieval) | E (+A for the retrieval section) | `docs/evaluation.md` |
| Setup instructions, README | D | `README.md` |
| `.env.example` | D | `.env.example` |
| Index build scripts / MCP build scripts / run scripts | A / B / D, E | `Makefile` targets |
| Prompt disclosure (template, all prompts, node mapping) | C (B, E follow the template) | `prompts/` |
| ≤ 7-min live demo + short presentation | D (lead), all present | slides, demo script |
| Clean repository | everyone; C enforces in review | |

**Integration order** (what unblocks whom): A's `products.parquet` → A's `search_products` behind B's
`rag.search` → C's graph switches from `TOOLS_MOCK=1` to the real MCP server → E's guards replace the
pass-through stubs → D's voice pipeline and UI switch from `AGENT_MOCK=1` to the real agent → E runs
ProofAgent v1, the team fixes the analysed failures, E runs v2.

**Final submission checklist:** voice E2E works live · ≥ 1 live MCP web comparison shown ·
citations with private doc IDs and live links · ProofAgent scorecard + ≥ 2 failure analyses ·
`prompts/` complete, one template, mapped to nodes · `.env.example` complete · `make` targets work
from a fresh clone · every `docs/*.md` filled.

## 7. How we collaborate (git)

- `main` must always pass `make test`. Nobody pushes to `main` directly; everything goes through a PR.
- Branch names: `<letter>/<topic>`, e.g. `a/hybrid-search`, `b/web-cache`, `c/router-node`.
- Small PRs, at least **1 approving review**. PRs that touch another member's folder need that member's review.
- **Changing a contract** (`schemas.py`, a tool's JSON schema, a `run_agent` / `check_*` / `reconcile`
  signature) needs approval from both sides of the boundary **and C**. Adding an optional field is fine;
  renaming or removing one breaks a teammate.
- Rebase on `main` often (`git pull --rebase origin main`).
- Never commit `.env`, API keys, `data/processed/`, `data/index/`, `logs/`, or large audio. All of these are already gitignored.
- Each commit message says what changed and why. Each PR description says how you tested it.

## 8. Decisions to make at kickoff

1. **Letters → people**, and add everyone as GitHub collaborators.
2. **Catalog slice.** Recommended: Toys & Games + Baby Products, plus uncategorized rows that carry a
   manufacturer-recommended age (a "kids' store", 7,499 products). Alternative: index all 10k, with category as a filter.
3. **LLM.** One default `LLM_MODEL` and who pays for the key. The code must stay swappable regardless,
   and C demonstrates ≥ 2 providers.
4. **Web search provider**: Serper (has a shopping endpoint with prices) or Tavily, and its key.
5. **TTS backend**: hosted (OpenAI) or local (Kokoro).
6. The internal deadline and a weekly integration slot.
