# Build / run entry points. Every target is a plain command, so Windows users can copy it.
# Each target is written by the member in its comment (A: data/index build scripts, B: MCP server,
# C: agent CLI, D: app, E: eval*). D keeps this file and the README run instructions consistent.
# Runs inside the uv-locked .venv by default (no activation needed); override with `make PY=python`.
PY ?= uv run python

.PHONY: install enrich data index mcp app agent eval eval-scenarios eval-retrieval test lint

install:          ## create/update .venv from uv.lock (all extras + dev tools)
	uv sync --all-extras

enrich:           ## stream Amazon Reviews 2023 -> data/processed/amazon2023 (ratings, brand, reviews; one-time, ~14 GB streamed)  (A)
	$(PY) -m voice_commerce.data.enrich_amazon2023

data:             ## raw CSV -> data/processed/products.parquet            (A)
	$(PY) -m voice_commerce.data.preprocess

index:            ## products.parquet -> data/index (vectors + BM25)         (A)
	$(PY) -m voice_commerce.retrieval.index

mcp:              ## start the two-tool MCP server on $$MCP_HOST:$$MCP_PORT  (B)
	$(PY) -m voice_commerce.mcp_server.server

agent:            ## one text turn from the CLI: make agent Q="wooden toy under 25"   (C)
	$(PY) -m voice_commerce.agent.runner "$(Q)"

app:              ## Streamlit UI                                            (D)
	$(PY) -m streamlit run app/streamlit_app.py

eval:             ## ProofAgent run; see handoff_E.md for all flags          (E)
	uv run proof run eval/proofagent/agent.py --agent voice-commerce-assistant \
	  --agent-version $$(git rev-parse --short HEAD) --profile default_multi_turn \
	  --context-dir eval/proofagent/context --extra-traps eval/proofagent/traps \
	  --json eval/results/proofagent_latest.json --markdown eval/results/proofagent_latest.md

eval-scenarios:   ## our stage-attributed scenario suite                     (E)
	$(PY) eval/run_scenarios.py

eval-retrieval:   ## Recall@k / MRR / nDCG ablation over search_products     (E)
	$(PY) eval/run_retrieval_eval.py

test:
	$(PY) -m pytest -q

lint:
	uv run ruff check src tests eval app
