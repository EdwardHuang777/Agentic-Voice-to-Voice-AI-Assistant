# Build / run entry points. Every target is a plain command, so Windows users can copy it.
# Each target is written by the member in its comment (A · wwang0731: data/index build scripts, B (EdwardHuang777): MCP server,
# C (Leo37257): agent CLI, D (T0MYYY): app, E (lucylyx03): eval*). D (T0MYYY) keeps this file and the README run instructions consistent.
# Runs inside the uv-locked .venv by default (no activation needed); override with `make PY=python`.
PY ?= uv run python

.PHONY: install enrich data index mcp mcp-schemas app agent eval eval-scenarios eval-voice eval-retrieval test lint

install:          ## create/update .venv from uv.lock (all extras + dev tools)
	uv sync --all-extras

enrich:           ## stream Amazon Reviews 2023 -> data/processed/amazon2023 (ratings, brand, reviews; one-time, ~14 GB streamed)  (A · wwang0731)
	$(PY) -m voice_commerce.data.enrich_amazon2023

data:             ## raw CSV -> data/processed/products.parquet            (A · wwang0731)
	$(PY) -m voice_commerce.data.preprocess

index:            ## products.parquet -> data/index (vectors + BM25)         (A · wwang0731)
	$(PY) -m voice_commerce.retrieval.index

mcp:              ## start the two-tool MCP server on $$MCP_HOST:$$MCP_PORT  (B · EdwardHuang777)
	$(PY) -m voice_commerce.mcp_server.server

mcp-schemas:      ## export tools/list + JSON schemas to docs/schemas/         (B · EdwardHuang777)
	$(PY) -m voice_commerce.mcp_server.export_schemas

agent:            ## one text turn from the CLI: make agent Q="wooden toy under 25"   (C · Leo37257)
	$(PY) -m voice_commerce.agent.runner "$(Q)"

app:              ## Streamlit UI                                            (D · T0MYYY)
	$(PY) -m streamlit run app/streamlit_app.py

eval:             ## ProofAgent run; see docs/evaluation.md for all flags          (E · lucylyx03)
	uv run proof run eval/proofagent/agent.py --agent voice-commerce-assistant \
	  --agent-version $$(git rev-parse --short HEAD) --profile default_multi_turn \
	  --context-dir eval/proofagent/context --extra-traps eval/proofagent/traps \
	  --json eval/results/proofagent_latest.json --markdown eval/results/proofagent_latest.md

eval-scenarios:   ## our stage-attributed scenario suite                     (E · lucylyx03)
	$(PY) eval/run_scenarios.py

eval-voice:       ## WER per speaker/noise + voice vs text (needs make mcp)       (E · lucylyx03)
	$(PY) eval/run_voice.py

eval-retrieval:   ## Recall@k / MRR / nDCG ablation over search_products     (E · lucylyx03)
	$(PY) eval/run_retrieval_eval.py

test:
	$(PY) -m pytest -q

lint:
	uv run ruff check src tests eval app
