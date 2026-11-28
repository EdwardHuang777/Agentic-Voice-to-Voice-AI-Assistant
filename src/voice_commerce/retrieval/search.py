"""Hybrid product search over the private catalog. Owner: A. Called by B's `rag.search` MCP tool.

Contract
--------
search_products(inp: RagSearchInput) -> RagSearchOutput

* vector similarity + BM25, fused (e.g. reciprocal rank fusion), then metadata filters from
  `inp.filters` (hard filters: price, age, category, brand; term filters on title/features/materials).
* optional cross-encoder rerank of the top ~30 when settings.reranker_model is set.
* never returns a product that violates a hard filter. `total_candidates` tells the agent whether
  the filters were too strict (0 = nothing matched, the agent may ask to relax).
* loads the index once per process (module-level cache): the MCP server calls this many times.

Quick check:  python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25
"""
from __future__ import annotations

from voice_commerce.schemas import RagSearchInput, RagSearchOutput


def search_products(inp: RagSearchInput) -> RagSearchOutput:
    raise NotImplementedError("TODO(A)")
