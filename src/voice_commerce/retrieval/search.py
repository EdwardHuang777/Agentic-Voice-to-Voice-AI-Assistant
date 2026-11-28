"""A's ONE exposed interface: hybrid product search over the private catalog. Owner: A.

    search_products(inp: RagSearchInput, *, mode=None, rerank=None) -> RagSearchOutput

Consumers: B's `rag.search` MCP tool (the only production caller) and E's retrieval evaluation,
which uses the keyword-only overrides for its ablation (mode='vector' | 'bm25' | 'hybrid', rerank on/off).
They default to settings.retrieval_mode / settings.reranker_model.

STUB STATUS: returns the fixture products (filtered by max_price) so B and E can start today. A
replaces the body; the signature and output model stay the same.

Requirements for the real implementation (details in handoff_A.md):
* vector similarity (embeddings via voice_commerce.llm.get_embeddings(), a hosted API) + BM25,
  fused (e.g. reciprocal rank fusion), then metadata filters from `inp.filters`; optional
  hosted-API reranker (settings.reranker_model).
* never returns a product that violates a hard filter (price, age, category, brand).
* `total_candidates` = matches after filters (0 tells the agent nothing fits).
* loads the index once per process (module-level cache); thread-safe reads.

Quick check:  python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25
"""
from __future__ import annotations

from voice_commerce.mocks import mock_rag_search
from voice_commerce.schemas import RagSearchInput, RagSearchOutput


def search_products(inp: RagSearchInput, *, mode: str | None = None, rerank: bool | None = None) -> RagSearchOutput:
    # TODO(A): real hybrid search. Fixture-backed stub with the final signature.
    return mock_rag_search(inp)
