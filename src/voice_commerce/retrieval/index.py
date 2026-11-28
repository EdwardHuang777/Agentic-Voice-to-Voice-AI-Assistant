"""Build the vector index (+ BM25 corpus) from products.parquet. Owner: A.

Run:  python -m voice_commerce.retrieval.index        (writes to settings.index_dir)

* Embeds `embed_text` with settings.embedding_model (default BAAI/bge-small-en-v1.5).
* Stores vectors + filterable metadata (price, age_min/max, category_top, brand, materials...) in a
  persistent Chroma collection (or FAISS + a metadata table; document the choice).
* Builds/serializes the BM25 corpus for the lexical half of hybrid search.
* Idempotent: re-running rebuilds from scratch; prints counts and elapsed time.
"""
from __future__ import annotations


def build_index():
    raise NotImplementedError("TODO(A)")


if __name__ == "__main__":
    build_index()
