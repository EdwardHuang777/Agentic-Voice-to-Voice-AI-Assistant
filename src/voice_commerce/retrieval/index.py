"""Build the vector index (+ BM25 corpus) from products.parquet. Owner: A.

Run:  python -m voice_commerce.retrieval.index        (writes to settings.index_dir)

* Embeds `embed_text` with voice_commerce.llm.get_embeddings() (hosted API; settings.embedding_model).
  Cache embeddings on disk keyed by (doc_id, embed_text hash, model) so rebuilds don't pay twice.
* Stores vectors + filterable metadata in a persistent Chroma collection (or FAISS + a metadata table).
* Builds/serializes the BM25 corpus for the lexical half of hybrid search.
* Idempotent; prints counts, API calls made, and elapsed time.
"""
from __future__ import annotations


def build_index():
    raise NotImplementedError("TODO(A)")


if __name__ == "__main__":
    build_index()
