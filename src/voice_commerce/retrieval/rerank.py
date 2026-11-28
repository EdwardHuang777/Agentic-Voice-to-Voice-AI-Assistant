"""Optional reranker over the fused top ~30, via a hosted API. Owner: A.

rerank(query: str, hits: list[ProductHit], top_k: int) -> list[ProductHit]

settings.reranker_model selects it, e.g. 'cohere:rerank-v3.5' (COHERE_API_KEY), or 'llm' to rerank
with voice_commerce.llm.get_chat_model("fast"). Empty = off. Keep it switchable for the ablation.
"""
