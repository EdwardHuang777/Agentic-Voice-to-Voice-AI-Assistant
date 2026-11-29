"""Optional reranker over the fused top ~30, via a hosted API. Owner: A (wwang0731).

rerank(query: str, hits: list[ProductHit], top_k: int) -> list[ProductHit]

settings.reranker_model selects it: 'cohere:<model>', e.g. 'cohere:rerank-v3.5' (needs COHERE_API_KEY and
`pip install -e ".[rerank]"`). Empty = off. search_products(rerank=False) skips it for E (lucylyx03)'s ablation.
An LLM reranker ('llm') would need a prompt in prompts/ (owned by C (Leo37257)) and is not implemented.

The reranker only reorders: the hits it receives already passed every hard filter.
Each returned hit gets 'rerank' in match_reasons; `score` keeps the retrieval relevance scale
(documented in search.py) so consumers' thresholds don't change when reranking is toggled.
"""
from __future__ import annotations

from functools import lru_cache

from voice_commerce.config import settings
from voice_commerce.schemas import ProductHit


@lru_cache(maxsize=1)
def _cohere_client():
    import cohere

    if not settings.cohere_api_key:
        raise RuntimeError("RERANKER_MODEL is cohere:* but COHERE_API_KEY is empty")
    return cohere.ClientV2(api_key=settings.cohere_api_key)


def _doc_text(h: ProductHit) -> str:
    parts = [h.title, h.brand or "", h.category or "", h.age_range or "", ", ".join(h.materials), h.features_snippet]
    return "\n".join(p for p in parts if p)


def rerank(query: str, hits: list[ProductHit], top_k: int) -> list[ProductHit]:
    if not hits:
        return hits
    provider, _, model = settings.reranker_model.partition(":")
    if provider != "cohere":
        raise NotImplementedError(f"reranker '{settings.reranker_model}' not supported; use cohere:<model>")
    res = _cohere_client().rerank(model=model or "rerank-v3.5", query=query,
                                  documents=[_doc_text(h) for h in hits], top_n=min(top_k, len(hits)))
    return [hits[r.index].model_copy(update={"match_reasons": [*hits[r.index].match_reasons, "rerank"]})
            for r in res.results]
